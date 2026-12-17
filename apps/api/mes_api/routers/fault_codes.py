"""Makinenin PLC arıza kodu / alarm listesi (ARCHITECTURE §14.2).

GET    /api/machines/{id}/fault-codes              liste + son 30 günün kullanım sayıları + listede olmayan kodlar
PUT    /api/machines/{id}/fault-codes              tüm liste (engineer+)
POST   /api/machines/{id}/fault-codes/import       dosya/metin → mevcut listeyle birleşmiş önizleme (kaydetmez)
GET    /api/machines/{id}/fault-codes.xlsx         Excel'e çıkar (aynı sütunlarla geri yüklenebilir)
POST   /api/machines/{id}/fault-codes/apply        nedeni boş geçmiş duruşlara eşlemeyi uygula
GET    /api/machines/{id}/fault-codes/unmapped     duruşlarda görülen, bir nedene bağlı olmayan kodlar (makine detayı)
"""

from __future__ import annotations

import io
import json
from typing import Annotated

import pymssql
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from mes_api.db import execute, fetch_all, fetch_one
from mes_api.deps import any_user, can_configure, get_db
from mes_api.fault_codes import GROUP_MAX, INT_MAX, INT_MIN, MAX_CODES, TEXT_MAX, ImportedCode, ParseResult, merge, parse_code_rows
from mes_api.oee.window import iso
from mes_api.plc import AddressError, parse_s7_address
from mes_api.plc_import import MAX_BYTES, read_text, read_xlsx
from mes_api.security import TokenUser
from mes_api.types import UtcDatetime

router = APIRouter(prefix="/api/machines", tags=["fault-codes"])

STATS_DAYS = 30
EXPORT_HEADERS = ["Kod", "Metin", "Grup", "Bit adresi", "Duruş nedeni", "Duruşa sayılır"]


class FaultCodeIn(BaseModel):
    code: Annotated[int, Field(ge=INT_MIN, le=INT_MAX)]
    plc_text: Annotated[str | None, Field(max_length=TEXT_MAX)] = None
    plc_group: Annotated[str | None, Field(max_length=GROUP_MAX)] = None
    bit_address: str | None = None
    reason_id: int | None = None
    counts_as_stop: bool = True

    @field_validator("code")
    @classmethod
    def _nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("0 arıza yok demektir; kod olarak kullanılamaz")
        return v

    @field_validator("plc_text", "plc_group", "bit_address")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("bit_address")
    @classmethod
    def _bit(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            a = parse_s7_address(v)
        except AddressError as e:
            raise ValueError(str(e)) from e
        if a.type != "X":
            raise ValueError(f"bit adresi X tipinde olmalı (ör. DB10,X0.0): {v}")
        return a.format()


class FaultCodeOut(FaultCodeIn):
    updated_at: UtcDatetime | None = None
    downtimes: int = 0          # son 30 günde bu kodla açılan duruşlar
    unassigned: int = 0         # bunlardan nedeni boş olanlar


class UnlistedCode(BaseModel):
    code: int
    downtimes: int
    total_seconds: int


class FaultCodeList(BaseModel):
    codes: list[FaultCodeOut]
    unlisted: list[UnlistedCode]    # duruşlarda görülen ama listede olmayan kodlar (son 30 gün)


class FaultCodesPut(BaseModel):
    codes: Annotated[list[FaultCodeIn], Field(max_length=MAX_CODES)]


class ApplyIn(BaseModel):
    days: Annotated[int, Field(ge=1, le=90)] = 7


def _require_machine(conn: pymssql.Connection, machine_id: int) -> None:
    if fetch_one(conn, "SELECT id FROM dbo.machines WHERE id = %s", (machine_id,)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Makine bulunamadı")


def _codes(conn: pymssql.Connection, machine_id: int) -> list[dict]:
    rows = fetch_all(conn, """
        SELECT f.code, f.plc_text, f.plc_group, f.bit_address, f.reason_id, f.counts_as_stop, f.updated_at,
               ISNULL(s.downtimes, 0) AS downtimes, ISNULL(s.unassigned, 0) AS unassigned
        FROM dbo.machine_fault_codes f
        LEFT JOIN (
            SELECT plc_fault_code, COUNT(*) AS downtimes, SUM(CASE WHEN reason_id IS NULL THEN 1 ELSE 0 END) AS unassigned
            FROM dbo.downtime_logs
            WHERE machine_id = %(m)s AND plc_fault_code IS NOT NULL AND start_ts >= DATEADD(day, -%(days)s, SYSUTCDATETIME())
            GROUP BY plc_fault_code
        ) s ON s.plc_fault_code = f.code
        WHERE f.machine_id = %(m)s ORDER BY f.code""", {"m": machine_id, "days": STATS_DAYS})
    for r in rows:
        r["counts_as_stop"] = bool(r["counts_as_stop"])
    return rows


@router.get("/{machine_id}/fault-codes", response_model=FaultCodeList, dependencies=[Depends(any_user)])
def list_fault_codes(machine_id: int, conn: pymssql.Connection = Depends(get_db)) -> dict:
    _require_machine(conn, machine_id)
    unlisted = fetch_all(conn, """
        SELECT d.plc_fault_code AS code, COUNT(*) AS downtimes,
               SUM(DATEDIFF(second, d.start_ts, ISNULL(d.end_ts, SYSUTCDATETIME()))) AS total_seconds
        FROM dbo.downtime_logs d
        WHERE d.machine_id = %(m)s AND d.plc_fault_code IS NOT NULL AND d.start_ts >= DATEADD(day, -%(days)s, SYSUTCDATETIME())
          AND NOT EXISTS (SELECT 1 FROM dbo.machine_fault_codes f WHERE f.machine_id = d.machine_id AND f.code = d.plc_fault_code)
        GROUP BY d.plc_fault_code ORDER BY COUNT(*) DESC, d.plc_fault_code""", {"m": machine_id, "days": STATS_DAYS})
    return {"codes": _codes(conn, machine_id), "unlisted": unlisted}


@router.put("/{machine_id}/fault-codes", response_model=FaultCodeList)
def put_fault_codes(machine_id: int, body: FaultCodesPut, user: TokenUser = Depends(can_configure),
                    conn: pymssql.Connection = Depends(get_db)) -> dict:
    _require_machine(conn, machine_id)
    codes, bits = set(), {}
    for c in body.codes:
        if c.code in codes:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Kod {c.code} listede birden fazla kez var")
        codes.add(c.code)
        if c.bit_address:
            if c.bit_address in bits:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                    f"{c.bit_address} adresi hem {bits[c.bit_address]} hem {c.code} koduna atanmış")
            bits[c.bit_address] = c.code
    reason_ids = {c.reason_id for c in body.codes if c.reason_id is not None}
    if reason_ids:
        found = {r["id"] for r in fetch_all(conn, "SELECT id FROM dbo.downtime_reasons WHERE id IN (SELECT value FROM OPENJSON(%s))",
                                            (json.dumps(sorted(reason_ids)),))}
        if missing := reason_ids - found:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Duruş nedeni bulunamadı: {', '.join(map(str, sorted(missing)))}")

    payload = json.dumps([c.model_dump() for c in body.codes], ensure_ascii=False)
    params = {"m": machine_id, "user": user.id, "j": payload}
    # Değişmeyen satırların updated_at'i korunur: yalnızca farklı olanlar güncellenir
    execute(conn, """
        DECLARE @src TABLE (code int PRIMARY KEY, plc_text nvarchar(400), plc_group nvarchar(64), bit_address varchar(24),
                            reason_id int, counts_as_stop bit);
        INSERT INTO @src SELECT code, plc_text, plc_group, bit_address, reason_id, counts_as_stop
        FROM OPENJSON(%(j)s) WITH (code int, plc_text nvarchar(400), plc_group nvarchar(64), bit_address varchar(24),
                                   reason_id int, counts_as_stop bit);
        DELETE f FROM dbo.machine_fault_codes f WHERE f.machine_id = %(m)s AND NOT EXISTS (SELECT 1 FROM @src s WHERE s.code = f.code);
        -- Bit adresi başka koda taşınıyorsa benzersiz indeks çakışmasın diye önce boşaltılır
        UPDATE f SET bit_address = NULL FROM dbo.machine_fault_codes f JOIN @src s ON s.code = f.code
        WHERE f.machine_id = %(m)s AND f.bit_address IS NOT NULL AND (s.bit_address IS NULL OR s.bit_address <> f.bit_address);
        UPDATE f SET plc_text = s.plc_text, plc_group = s.plc_group, bit_address = s.bit_address, reason_id = s.reason_id,
                     counts_as_stop = s.counts_as_stop, updated_at = SYSUTCDATETIME(), updated_by = %(user)s
        FROM dbo.machine_fault_codes f JOIN @src s ON s.code = f.code
        WHERE f.machine_id = %(m)s AND EXISTS (
            SELECT f.plc_text, f.plc_group, f.bit_address, f.reason_id, f.counts_as_stop
            EXCEPT SELECT s.plc_text, s.plc_group, s.bit_address, s.reason_id, s.counts_as_stop);
        INSERT INTO dbo.machine_fault_codes (machine_id, code, plc_text, plc_group, bit_address, reason_id, counts_as_stop, updated_by)
        SELECT %(m)s, s.code, s.plc_text, s.plc_group, s.bit_address, s.reason_id, s.counts_as_stop, %(user)s
        FROM @src s WHERE NOT EXISTS (SELECT 1 FROM dbo.machine_fault_codes f WHERE f.machine_id = %(m)s AND f.code = s.code);
    """, params)
    conn.commit()
    return list_fault_codes(machine_id, conn)


def _alarm_tags(conn: pymssql.Connection, machine_id: int) -> dict[str, tuple[int, int, int]]:
    row = fetch_one(conn, "SELECT tags_json FROM dbo.machine_plc_configs WHERE machine_id = %s", (machine_id,))
    out: dict[str, tuple[int, int, int]] = {}
    for t in json.loads(row["tags_json"]) if row else []:
        if t.get("role") == "alarm_bits":
            a = parse_s7_address(t["address"])
            out[t["name"]] = (a.db, a.offset, a.count or 1)
    return out


def _reason_lookup(conn: pymssql.Connection) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in fetch_all(conn, "SELECT id, code, name FROM dbo.downtime_reasons WHERE is_active = 1"):
        out.setdefault(r["name"].strip().lower(), r["id"])
        out.setdefault(r["code"].strip().lower(), r["id"])
    return out


@router.post("/{machine_id}/fault-codes/import", dependencies=[Depends(can_configure)])
async def import_fault_codes(
    machine_id: int,
    file: UploadFile | None = File(default=None, description="WinCC alarm listesi (.xlsx) veya V-MES'in Excel çıktısı / .csv"),
    text: str | None = Form(default=None, description="Excel'den kopyalanan satırlar (başlık satırıyla)"),
    conn: pymssql.Connection = Depends(get_db),
) -> dict:
    """Dosyadaki kodları makinenin mevcut listesiyle birleştirip önizleme döner. Hiçbir şey kaydedilmez."""
    if file is None and not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bir dosya yükleyin veya metin yapıştırın")
    machine_file = None
    rows: list[list[object]] = []
    if file is not None:
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Dosya en fazla 2 MB olabilir")
        if (file.filename or "").lower().endswith(".json") or data.lstrip()[:1] == b"{":
            machine_file = _read_machine_file(data)
        else:
            try:
                if (file.filename or "").lower().endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
                    rows = await run_in_threadpool(read_xlsx, data)
                else:
                    rows = read_text(data.decode("utf-8-sig", errors="replace"))
            except Exception:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                    "Dosya okunamadı; .xlsx, .csv veya V-MES makine dosyası (.json) olmalı")
    else:
        if len(text or "") > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Metin çok uzun")
        rows = read_text(text or "")

    def run() -> dict:
        _require_machine(conn, machine_id)
        existing = [{k: c[k] for k in ("code", "plc_text", "plc_group", "bit_address", "reason_id", "counts_as_stop")}
                    for c in _codes(conn, machine_id)]
        reasons = _reason_lookup(conn)
        parsed = _machine_file_codes(machine_file, reasons) if machine_file else parse_code_rows(rows, _alarm_tags(conn, machine_id), reasons)
        return merge(existing, parsed)

    return await run_in_threadpool(run)


def _read_machine_file(data: bytes):
    from mes_api.tanimlar.model import MakineDosyasi   # döngüsel içe aktarmayı önler (model bu modülün FaultCodeIn'ini kullanır)

    try:
        return MakineDosyasi.model_validate_json(data)
    except ValidationError as exc:
        first = exc.errors(include_url=False)[0]
        where = ".".join(str(x) for x in first["loc"])
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"V-MES makine dosyası okunamadı ({where}: {first['msg'].removeprefix('Value error, ')})")


def _machine_file_codes(doc, reasons: dict[str, int]) -> ParseResult:
    """Makine dosyasındaki kod listesi; duruş nedenleri koduyla bu kurulumdaki nedenlere eşlenir."""
    out = ParseResult()
    missing: set[str] = set()
    for i, f in enumerate(doc.machine.fault_codes, start=1):
        reason_id = reasons.get(f.reason.strip().lower()) if f.reason else None
        if f.reason and reason_id is None:
            missing.add(f.reason)
        out.rows.append(ImportedCode(code=f.code, plc_text=f.plc_text, plc_group=f.plc_group, bit_address=f.bit_address,
                                     reason_id=reason_id, counts_as_stop=f.counts_as_stop, has_reason=reason_id is not None, line=i))
    if missing:
        out.warnings.append(f"Bu kurulumda olmayan duruş nedenleri boş bırakıldı: {', '.join(sorted(missing))}")
    return out


@router.get("/{machine_id}/fault-codes.xlsx", dependencies=[Depends(any_user)])
def export_fault_codes(machine_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    from openpyxl import Workbook

    machine = fetch_one(conn, "SELECT code FROM dbo.machines WHERE id = %s", (machine_id,))
    if machine is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Makine bulunamadı")
    reasons = {r["id"]: r["name"] for r in fetch_all(conn, "SELECT id, name FROM dbo.downtime_reasons")}
    wb = Workbook()
    ws = wb.active
    ws.title = "Arıza kodları"
    ws.append(EXPORT_HEADERS)
    for c in _codes(conn, machine_id):
        ws.append([c["code"], c["plc_text"], c["plc_group"], c["bit_address"], reasons.get(c["reason_id"]),
                   "evet" if c["counts_as_stop"] else "hayır"])
    for col, width in zip("ABCDEF", (10, 60, 16, 14, 24, 14)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{machine["code"]}-ariza-kodlari.xlsx"'})


@router.post("/{machine_id}/fault-codes/apply", dependencies=[Depends(can_configure)])
def apply_fault_codes(machine_id: int, body: ApplyIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Son N gündeki, nedeni boş ve PLC kodu eşlenmiş duruşlara nedeni yazar (reason_source = 'plc')."""
    _require_machine(conn, machine_id)
    n = execute(conn, """
        UPDATE d SET reason_id = f.reason_id, reason_source = 'plc'
        FROM dbo.downtime_logs d
        JOIN dbo.machine_fault_codes f ON f.machine_id = d.machine_id AND f.code = d.plc_fault_code AND f.counts_as_stop = 1
        JOIN dbo.downtime_reasons r ON r.id = f.reason_id AND r.is_active = 1
        WHERE d.machine_id = %(m)s AND d.reason_id IS NULL AND d.start_ts >= DATEADD(day, -%(days)s, SYSUTCDATETIME())""",
        {"m": machine_id, "days": body.days})
    conn.commit()
    return {"updated": n}


@router.get("/{machine_id}/fault-codes/unmapped", dependencies=[Depends(any_user)])
def unmapped_fault_codes(machine_id: int, days: Annotated[int, Query(ge=1, le=90)] = 30,
                         conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    """Son N günde duruşlara yazılmış, listede olmayan veya bir (aktif) nedene bağlı olmayan PLC kodları.

    Duruşa sayılmayan kodlar (uyarılar) gösterilmez. Toplam süreye göre azalan sırada.
    """
    _require_machine(conn, machine_id)
    rows = fetch_all(conn, """
        SELECT d.plc_fault_code AS code, MAX(f.plc_text) AS plc_text,
               CAST(MAX(CASE WHEN f.code IS NULL THEN 0 ELSE 1 END) AS bit) AS listed,
               COUNT(*) AS downtimes, SUM(CASE WHEN d.reason_id IS NULL THEN 1 ELSE 0 END) AS unassigned,
               SUM(DATEDIFF(second, d.start_ts, ISNULL(d.end_ts, SYSUTCDATETIME()))) AS total_seconds,
               MAX(d.start_ts) AS last_ts
        FROM dbo.downtime_logs d
        LEFT JOIN dbo.machine_fault_codes f ON f.machine_id = d.machine_id AND f.code = d.plc_fault_code
        LEFT JOIN dbo.downtime_reasons r ON r.id = f.reason_id AND r.is_active = 1
        WHERE d.machine_id = %(m)s AND d.plc_fault_code IS NOT NULL AND d.start_ts >= DATEADD(day, -%(days)s, SYSUTCDATETIME())
          AND r.id IS NULL AND ISNULL(f.counts_as_stop, 1) = 1
        GROUP BY d.plc_fault_code
        ORDER BY total_seconds DESC, d.plc_fault_code""", {"m": machine_id, "days": days})
    for r in rows:
        r["listed"] = bool(r["listed"])
        r["last_ts"] = iso(r["last_ts"])
    return rows
