"""Tanım dosyası (ARCHITECTURE §7.3): kurulumun tanımlarını dışa aktarma, boş kuruluma içe aktarma, makine dosyası.

GET  /api/admin/tanimlar/export             tüm tanımlar (yönetici; dosyada IP adresleri ve ağ yapısı var)
POST /api/admin/tanimlar/import?apply=...   doğrula + özet; apply=true ise boş kuruluma yaz (yönetici)
GET  /api/machines/{id}/tanim               tek makinenin PLC konfigürasyonu ve arıza kodları (makine kopyalama)
"""

from __future__ import annotations

from datetime import datetime

import pymssql
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from starlette.concurrency import run_in_threadpool

from mes_api.deps import admin_only, can_configure, get_db
from mes_api.security import TokenUser
from mes_api.tanimlar.export import dump, export_definitions, export_machine
from mes_api.tanimlar.importer import blocking_message, import_definitions

router = APIRouter(prefix="/api", tags=["tanimlar"])

# Tanım dosyası makine sayısıyla büyür (tag ve alarm listeleri); TIA içe aktarma sınırından geniş tutulur
MAX_DEFINITION_BYTES = 20 * 1024 * 1024


def _download(text: str, filename: str) -> Response:
    return Response(content=text.encode("utf-8"), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/admin/tanimlar/export", dependencies=[Depends(admin_only)])
def export_all(conn: pymssql.Connection = Depends(get_db)) -> Response:
    doc = export_definitions(conn)
    return _download(dump(doc), f"vmes-tanimlar-{datetime.now():%Y%m%d-%H%M}.json")


@router.post("/admin/tanimlar/import")
async def import_all(file: UploadFile = File(...), apply: bool = False, user: TokenUser = Depends(admin_only),
                     conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Önce apply=false ile önizleme (doğrulama + özet), sonra apply=true ile yazım. Hata varsa hiçbir şey yazılmaz."""
    data = await file.read(MAX_DEFINITION_BYTES + 1)
    if len(data) > MAX_DEFINITION_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Dosya en fazla 20 MB olabilir")
    report = await run_in_threadpool(import_definitions, conn, data, user.id, not apply)
    out = report.as_dict()
    out["blocking_message"] = blocking_message(report.blocking) if report.blocking else None
    return out


@router.get("/machines/{machine_id}/tanim", dependencies=[Depends(can_configure)])
def export_machine_file(machine_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    doc = export_machine(conn, machine_id)
    if doc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Makine bulunamadı")
    return _download(dump(doc), f"vmes-makine-{doc.machine.code}.json")

