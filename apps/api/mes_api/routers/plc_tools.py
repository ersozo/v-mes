"""PLC yardımcıları: TIA Portal DB tablosundan tag içe aktarma (öneri; kaydetmez) ve bağlantı testi."""

from __future__ import annotations

import pymssql
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from starlette.concurrency import run_in_threadpool

from mes_api.db import fetch_all
from mes_api.deps import can_configure, get_db
from mes_api.flows import plc_test
from mes_api.flows.generator import MachineSpec, TagSpec
from mes_api.flows.nodered import NodeRedAdmin
from mes_api.flows.repository import EdgeRow
from mes_api.plc_import import MAX_BYTES, parse_pdf, parse_rows, read_text, read_xlsx
from mes_api.routers.hierarchy import PlcConfigIn
from mes_api.settings import NodeRedSettings

router = APIRouter(prefix="/api/plc", tags=["plc"], dependencies=[Depends(can_configure)])


@router.post("/import")
async def import_tags(
    file: UploadFile | None = File(default=None, description="TIA'dan dışa aktarılmış .xlsx/.csv veya DB'nin yazdırıldığı .pdf"),
    text: str | None = Form(default=None, description="DB editöründen kopyalanan satırlar (sekmeyle ayrılmış)"),
    db_number: int | None = Form(default=None, ge=1, le=65535),
) -> dict:
    """Dosyadaki/metindeki satırlardan tag adayları döner. Hiçbir şey kaydedilmez."""
    if file is None and not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bir dosya yükleyin veya metin yapıştırın")
    if file is not None:
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Dosya en fazla 2 MB olabilir")
        name = (file.filename or "").lower()
        try:
            if name.endswith(".pdf") or data[:5] == b"%PDF-":
                return await run_in_threadpool(parse_pdf, data, db_number)
            if name.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
                rows = await run_in_threadpool(read_xlsx, data)
            else:
                rows = read_text(data.decode("utf-8-sig", errors="replace"))
        except Exception:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Dosya okunamadı; .xlsx, .csv veya TIA'dan yazdırılmış .pdf olmalı")
    else:
        if len(text or "") > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Metin çok uzun")
        rows = read_text(text or "")
    return parse_rows(rows, db_number)


@router.post("/test")
async def test_connection(body: PlcConfigIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    """PLC bağlantı testi: edge'in Node-RED'i üzerinden tek seferlik okuma (kaydedilmemiş ayarlarla da çalışır).

    Edge'e geçici bir test sekmesi dağıtılır ve en fazla ~30 sn içinde kaldırılır; diğer hatların okuması kesilmez.
    Yanıt: bağlantı durumu, tag başına okunan değer, hata teşhisi (ulaşılamıyor, PUT/GET, adres…).
    """
    if body.edge_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Testi yapacak edge'i seçin")
    rows = await run_in_threadpool(fetch_all, conn, "SELECT id, code, name, nodered_url, is_active, kind FROM dbo.edges WHERE id = %s", (body.edge_id,))
    if not rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Seçilen edge bulunamadı")
    edge = EdgeRow(**rows[0])
    machine = MachineSpec(code="test", name="test", edge=edge.code, host=body.host, port=body.port, rack=body.rack,
                          slot=body.slot, poll_ms=body.poll_ms, tags=tuple(TagSpec(name=t.name, address=t.address, role=t.role) for t in body.tags))

    def run() -> dict:
        with NodeRedAdmin(NodeRedSettings.for_edge(edge.kind, edge.nodered_url)) as nr:
            return plc_test.run_test(nr, edge.code, machine)

    try:
        return await run_in_threadpool(run)
    except Exception as exc:   # Node-RED'e ulaşılamadı / kimlik doğrulama / deploy hatası
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Edge Node-RED'i ile test yapılamadı ({edge.code}): {exc}") from exc
