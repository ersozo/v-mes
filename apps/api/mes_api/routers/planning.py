"""Vardiya planlaması: sürümlü vardiyalar, çalışma düzenleri ve hat planı (ARCHITECTURE §14, aşama 8).

- Vardiya saatleri/günleri/molaları "şu tarihten itibaren geçerli" sürümlerdir; rapor motoru her gün o gün geçerli sürümü kullanır.
- Çalışma düzeni, fabrikanın vardiyalarından seçilmiş adlı kümedir (boş küme = üretim yok).
- Hat planı: hat → düzen, başlangıç–bitiş günü (bitiş yok → süresiz). Aralıklar çakışmaz; yeni aralık eskileri böler.
  Plan kaydı olmayan gün → fabrikanın bütün vardiyaları.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import Annotated

import pymssql
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, model_validator

from mes_api import crud
from mes_api.db import execute, fetch_all, fetch_one
from mes_api.deps import any_user, can_configure, get_db
from mes_api.oee.calendar import to_local
from mes_api.oee.repository import plant_timezone
from mes_api.oee.window import utcnow
from mes_api.routers.hierarchy import resolve_site
from mes_api.security import TokenUser
from mes_api.types import UtcDatetime

router = APIRouter(prefix="/api", tags=["planning"])

ShortName = Annotated[str, Field(min_length=1, max_length=50)]
ONE_DAY = timedelta(days=1)


def local_today(conn: pymssql.Connection) -> date:
    return to_local(utcnow(), plant_timezone(conn)).date()


def _in(ids: list[int]) -> str:
    return ", ".join(str(int(i)) for i in ids)   # tamsayılar; enjeksiyon riski yok


# --- Vardiyalar ------------------------------------------------------------------

class PlannedStopIn(BaseModel):
    name: ShortName
    start_local: time
    duration_minutes: int = Field(ge=1, le=480)


class PlannedStopOut(PlannedStopIn):
    id: int


def _minutes_between(a: time, b: time) -> int:
    """a'dan b'ye ileri yönde dakika (gece yarısını aşabilir)."""
    return ((b.hour * 60 + b.minute) - (a.hour * 60 + a.minute)) % (24 * 60)


class ShiftTimes(BaseModel):
    """Saatler fabrika yerel saatidir. end_local < start_local ise vardiya gece yarısını aşar.
    days_mask: vardiyanın başladığı günler; bit0 = Pazartesi … bit6 = Pazar."""

    start_local: time
    end_local: time
    days_mask: int = Field(default=127, ge=1, le=127)
    planned_stops: list[PlannedStopIn] = []

    @model_validator(mode="after")
    def _check(self) -> ShiftTimes:
        if self.start_local == self.end_local:
            raise ValueError("vardiya başlangıç ve bitiş saati aynı olamaz")
        length = _minutes_between(self.start_local, self.end_local)
        spans = []
        for stop in self.planned_stops:
            offset = _minutes_between(self.start_local, stop.start_local)
            if offset + stop.duration_minutes > length:
                raise ValueError(f'"{stop.name}" planlı duruşu vardiya süresinin dışına taşıyor')
            spans.append((offset, offset + stop.duration_minutes, stop))
        # Molalar çakışmamalı (aynı saate girilmiş çay/yemek gibi giriş hataları)
        spans.sort(key=lambda x: x[0])
        for (_, end, a), (start, _, b) in zip(spans, spans[1:]):
            if start < end:
                raise ValueError(f'"{a.name}" ({a.start_local.strftime("%H:%M")}, {a.duration_minutes} dk) ile '
                                 f'"{b.name}" ({b.start_local.strftime("%H:%M")}) çakışıyor')
        return self


class ShiftIn(ShiftTimes):
    """valid_from: ilk sürümün geçerlilik başlangıcı; null → başlangıçtan beri."""

    site_id: int | None = Field(default=None, description="tek fabrikalı kurulumda boş bırakılabilir")
    name: ShortName
    valid_from: date | None = None


class ShiftChange(ShiftTimes):
    """valid_from günü ve sonrası için yeni saatler; o günden sonraki sürümler silinir.
    null → vardiyanın bütün geçmişi bu saatlerle değiştirilir (geçmiş raporlar da değişir)."""

    name: ShortName
    valid_from: date | None


class ShiftVersionOut(BaseModel):
    id: int
    valid_from: date | None
    start_local: time
    end_local: time
    days_mask: int
    planned_stops: list[PlannedStopOut]


class ShiftOut(BaseModel):
    """Üst düzey saatler bugün geçerli (yoksa ilk gelecek) sürümündür; versions bütün sürümlerdir (eskiden yeniye)."""

    id: int
    site_id: int
    name: str
    valid_from: date | None
    start_local: time
    end_local: time
    days_mask: int
    planned_stops: list[PlannedStopOut]
    versions: list[ShiftVersionOut]


def _shifts(conn: pymssql.Connection, site_id: int | None = None, shift_id: int | None = None) -> list[dict]:
    where, params = [], []
    if site_id is not None:
        where.append("s.site_id = %s")
        params.append(site_id)
    if shift_id is not None:
        where.append("s.id = %s")
        params.append(shift_id)
    shifts = fetch_all(conn, "SELECT s.id, s.site_id, s.name FROM dbo.shifts s" + (" WHERE " + " AND ".join(where) if where else ""), tuple(params))
    if not shifts:
        return []
    ids = _in([s["id"] for s in shifts])
    versions = fetch_all(conn, f"""SELECT id, shift_id, valid_from, start_local, end_local, days_mask FROM dbo.shift_versions
                                   WHERE shift_id IN ({ids}) ORDER BY shift_id, ISNULL(valid_from, '0001-01-01')""")
    stops = fetch_all(conn, f"""SELECT p.id, p.shift_version_id, p.name, p.start_local, p.duration_minutes FROM dbo.planned_stop_definitions p
                                JOIN dbo.shift_versions v ON v.id = p.shift_version_id WHERE v.shift_id IN ({ids}) ORDER BY p.start_local""")
    today = local_today(conn)
    out = []
    for s in shifts:
        vs = [{**v, "planned_stops": [st for st in stops if st["shift_version_id"] == v["id"]]} for v in versions if v["shift_id"] == s["id"]]
        past = [v for v in vs if v["valid_from"] is None or v["valid_from"] <= today]
        current = past[-1] if past else vs[0]
        out.append({**s, **{k: current[k] for k in ("valid_from", "start_local", "end_local", "days_mask", "planned_stops")}, "versions": vs})
    # Bugünkü başlangıç saatine göre sıralı (pymssql TIME'ı time ya da str döndürebilir; ikisinin de str'si "HH:MM:SS")
    return sorted(out, key=lambda s: (s["site_id"], str(s["start_local"])))


def _insert_version(conn: pymssql.Connection, shift_id: int, valid_from: date | None, body: ShiftTimes) -> None:
    row = fetch_one(conn, """INSERT INTO dbo.shift_versions (shift_id, valid_from, start_local, end_local, days_mask) OUTPUT inserted.id
                             VALUES (%s, %s, %s, %s, %s)""",
                    (shift_id, valid_from, body.start_local.isoformat(), body.end_local.isoformat(), body.days_mask))
    assert row is not None
    for st in body.planned_stops:
        execute(conn, "INSERT INTO dbo.planned_stop_definitions (shift_version_id, name, start_local, duration_minutes) VALUES (%s, %s, %s, %s)",
                (row["id"], st.name, st.start_local.isoformat(), st.duration_minutes))


def _shift_or_404(conn: pymssql.Connection, shift_id: int) -> dict:
    rows = _shifts(conn, shift_id=shift_id)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vardiya bulunamadı")
    return rows[0]


@router.get("/shifts", response_model=list[ShiftOut], dependencies=[Depends(any_user)])
def list_shifts(site_id: int | None = None, conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    return _shifts(conn, site_id=site_id)


@router.post("/shifts", response_model=ShiftOut, status_code=201, dependencies=[Depends(can_configure)])
def create_shift(body: ShiftIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    site_id = resolve_site(conn, body.site_id)
    shift_id = crud.insert(conn, "shifts", {"site_id": site_id, "name": body.name})
    _insert_version(conn, shift_id, body.valid_from, body)
    conn.commit()
    return _shift_or_404(conn, shift_id)


@router.put("/shifts/{shift_id}", response_model=ShiftOut, dependencies=[Depends(can_configure)])
def change_shift(shift_id: int, body: ShiftChange, conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Ad her zaman bütün sürümler için değişir; saatler valid_from gününden itibaren yeni sürüm olur."""
    crud.get_or_404(conn, "shifts", shift_id, "id", "Vardiya")
    crud.update(conn, "shifts", shift_id, {"name": body.name})
    if body.valid_from is None:
        execute(conn, "DELETE FROM dbo.shift_versions WHERE shift_id = %s", (shift_id,))
    else:
        execute(conn, "DELETE FROM dbo.shift_versions WHERE shift_id = %s AND valid_from >= %s", (shift_id, body.valid_from))
    _insert_version(conn, shift_id, body.valid_from, body)
    conn.commit()
    return _shift_or_404(conn, shift_id)


@router.delete("/shifts/{shift_id}/versions/{version_id}", response_model=ShiftOut, dependencies=[Depends(can_configure)])
def delete_shift_version(shift_id: int, version_id: int, conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Yanlış girilmiş bir sürümü geri alır; önceki sürüm o günden itibaren yeniden geçerli olur."""
    shift = _shift_or_404(conn, shift_id)
    if not any(v["id"] == version_id for v in shift["versions"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vardiya sürümü bulunamadı")
    if len(shift["versions"]) == 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Vardiyanın tek sürümü silinemez; vardiyayı silin")
    execute(conn, "DELETE FROM dbo.shift_versions WHERE id = %s", (version_id,))
    conn.commit()
    return _shift_or_404(conn, shift_id)


@router.delete("/shifts/{shift_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_shift(shift_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    crud.get_or_404(conn, "shifts", shift_id, "id", "Vardiya")
    used = fetch_all(conn, """SELECT p.name FROM dbo.work_pattern_shifts ps JOIN dbo.work_patterns p ON p.id = ps.pattern_id
                              WHERE ps.shift_id = %s ORDER BY p.sort_order, p.name""", (shift_id,))
    if used:
        names = ", ".join(f'"{r["name"]}"' for r in used)
        raise HTTPException(status.HTTP_409_CONFLICT, f"Vardiya şu çalışma düzenlerinde kullanılıyor: {names}; önce düzenlerden çıkarın")
    crud.delete(conn, "shifts", shift_id, "Vardiya")
    conn.commit()
    return Response(status_code=204)


# --- Çalışma düzenleri ----------------------------------------------------------------

class PatternIn(BaseModel):
    site_id: int | None = Field(default=None, description="tek fabrikalı kurulumda boş bırakılabilir")
    name: ShortName
    sort_order: int = 0
    shift_ids: list[int] = Field(default=[], description="boş → üretim yok")


class PatternPatch(BaseModel):
    name: ShortName | None = None
    sort_order: int | None = None
    shift_ids: list[int] | None = None


class PatternOut(BaseModel):
    """locked: düzen bugün ya da geçmişte başlamış bir planda kullanıldı; vardiyaları değiştirilemez (geçmiş korunur)."""

    id: int
    site_id: int
    name: str
    sort_order: int
    shift_ids: list[int]
    in_use: bool
    locked: bool


def _patterns(conn: pymssql.Connection, site_id: int | None = None, pattern_id: int | None = None) -> list[dict]:
    where, params = [], []
    if site_id is not None:
        where.append("p.site_id = %s")
        params.append(site_id)
    if pattern_id is not None:
        where.append("p.id = %s")
        params.append(pattern_id)
    rows = fetch_all(conn, """
        SELECT p.id, p.site_id, p.name, p.sort_order,
               CAST(CASE WHEN EXISTS (SELECT 1 FROM dbo.line_plans lp WHERE lp.pattern_id = p.id) THEN 1 ELSE 0 END AS bit) AS in_use,
               CAST(CASE WHEN EXISTS (SELECT 1 FROM dbo.line_plans lp WHERE lp.pattern_id = p.id AND lp.start_date <= %s) THEN 1 ELSE 0 END AS bit) AS locked
        FROM dbo.work_patterns p""" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY p.site_id, p.sort_order, p.name",
        (local_today(conn), *params))
    links = fetch_all(conn, "SELECT pattern_id, shift_id FROM dbo.work_pattern_shifts")
    for r in rows:
        r["shift_ids"] = sorted(l["shift_id"] for l in links if l["pattern_id"] == r["id"])
    return rows


def _pattern_or_404(conn: pymssql.Connection, pattern_id: int) -> dict:
    rows = _patterns(conn, pattern_id=pattern_id)
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Çalışma düzeni bulunamadı")
    return rows[0]


def _check_pattern_shifts(conn: pymssql.Connection, site_id: int, shift_ids: list[int]) -> list[int]:
    ids = sorted(set(shift_ids))
    if ids:
        known = {r["id"] for r in fetch_all(conn, f"SELECT id FROM dbo.shifts WHERE site_id = %s AND id IN ({_in(ids)})", (site_id,))}
        if missing := [i for i in ids if i not in known]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Bu fabrikada vardiya bulunamadı: {', '.join(map(str, missing))}")
    return ids


def _save_pattern_shifts(conn: pymssql.Connection, pattern_id: int, ids: list[int]) -> None:
    execute(conn, "DELETE FROM dbo.work_pattern_shifts WHERE pattern_id = %s", (pattern_id,))
    for shift_id in ids:
        execute(conn, "INSERT INTO dbo.work_pattern_shifts (pattern_id, shift_id) VALUES (%s, %s)", (pattern_id, shift_id))


@router.get("/work-patterns", response_model=list[PatternOut], dependencies=[Depends(any_user)])
def list_patterns(site_id: int | None = None, conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    return _patterns(conn, site_id=site_id)


@router.post("/work-patterns", response_model=PatternOut, status_code=201, dependencies=[Depends(can_configure)])
def create_pattern(body: PatternIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    site_id = resolve_site(conn, body.site_id)
    ids = _check_pattern_shifts(conn, site_id, body.shift_ids)
    pattern_id = crud.insert(conn, "work_patterns", {"site_id": site_id, "name": body.name, "sort_order": body.sort_order})
    _save_pattern_shifts(conn, pattern_id, ids)
    conn.commit()
    return _pattern_or_404(conn, pattern_id)


@router.patch("/work-patterns/{pattern_id}", response_model=PatternOut, dependencies=[Depends(can_configure)])
def update_pattern(pattern_id: int, body: PatternPatch, conn: pymssql.Connection = Depends(get_db)) -> dict:
    current = _pattern_or_404(conn, pattern_id)
    if body.shift_ids is not None:
        ids = _check_pattern_shifts(conn, current["site_id"], body.shift_ids)
        if ids != current["shift_ids"]:
            if current["locked"]:
                raise HTTPException(status.HTTP_409_CONFLICT,
                                    "Bu düzen başlamış planlarda kullanıldı; vardiyalarını değiştirmek geçmiş raporları değiştirir. Yeni bir düzen oluşturun")
            _save_pattern_shifts(conn, pattern_id, ids)
    crud.update(conn, "work_patterns", pattern_id, body.model_dump(exclude_unset=True, exclude_none=True, exclude={"shift_ids"}))
    conn.commit()
    return _pattern_or_404(conn, pattern_id)


@router.delete("/work-patterns/{pattern_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_pattern(pattern_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    if _pattern_or_404(conn, pattern_id)["in_use"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "Düzen hat planlarında kullanılıyor; silinemez")
    crud.delete(conn, "work_patterns", pattern_id, "Çalışma düzeni")
    conn.commit()
    return Response(status_code=204)


# --- Hat planı ---------------------------------------------------------------------

@dataclass(frozen=True)
class PlanRow:
    start: date
    end: date | None          # None → süresiz
    pattern_id: int
    created_by: int | None = None
    created_at: datetime | None = None   # None → yeni kayıt


def _overlaps(r: PlanRow, start: date, end: date | None) -> bool:
    return (end is None or r.start <= end) and (r.end is None or r.end >= start)


def apply_range(rows: list[PlanRow], start: date, end: date | None, pattern_id: int | None, user_id: int | None) -> list[PlanRow]:
    """Bir hattın plan kayıtlarına [start, end] aralığını yazar: kesişen kayıtlar bölünür/kırpılır, sonra yeni kayıt eklenir
    (pattern_id None → aralık temizlenir, o günler fabrikanın bütün vardiyalarına döner). Yeni kayda bitişik aynı
    düzenli kayıtlar onunla birleştirilir. Sonuç başlangıca göre sıralıdır ve çakışmaz."""
    out: list[PlanRow] = []
    for r in rows:
        if not _overlaps(r, start, end):
            out.append(r)
            continue
        if r.start < start:
            out.append(replace(r, end=start - ONE_DAY))
        if end is not None and (r.end is None or r.end > end):
            out.append(replace(r, start=end + ONE_DAY))
    if pattern_id is not None:
        new = PlanRow(start, end, pattern_id, user_id)
        for r in sorted(out, key=lambda x: x.start):
            if r.pattern_id != pattern_id:
                continue
            if r.end is not None and r.end + ONE_DAY == new.start:
                new = replace(new, start=r.start)
                out.remove(r)
            elif new.end is not None and new.end + ONE_DAY == r.start:
                new = replace(new, end=r.end)
                out.remove(r)
        out.append(new)
    return sorted(out, key=lambda x: x.start)


class PlanApply(BaseModel):
    line_ids: list[int] = Field(min_length=1)
    pattern_id: int | None = Field(description="null → aralığın planını kaldır (fabrikanın bütün vardiyaları)")
    start_date: date
    end_date: date | None = Field(default=None, description="null → süresiz")

    @model_validator(mode="after")
    def _check(self) -> PlanApply:
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("bitiş günü başlangıçtan önce olamaz")
        return self


class PlanOut(BaseModel):
    id: int
    line_id: int
    pattern_id: int
    start_date: date
    end_date: date | None
    created_by: str | None
    created_at: UtcDatetime


_PLAN_SELECT = """
SELECT p.id, p.line_id, p.pattern_id, p.start_date, p.end_date, u.username AS created_by, p.created_at
FROM dbo.line_plans p JOIN dbo.lines l ON l.id = p.line_id JOIN dbo.areas a ON a.id = l.area_id
LEFT JOIN dbo.users u ON u.id = p.created_by
"""


@router.get("/line-plans", response_model=list[PlanOut], dependencies=[Depends(any_user)])
def list_plans(from_: date | None = Query(default=None, alias="from"), to: date | None = None, site_id: int | None = None,
               line_id: int | None = None, conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    """[from, to] günleriyle kesişen plan kayıtları."""
    where, params = [], []
    if from_ is not None:
        where.append("(p.end_date IS NULL OR p.end_date >= %s)")
        params.append(from_)
    if to is not None:
        where.append("p.start_date <= %s")
        params.append(to)
    if site_id is not None:
        where.append("a.site_id = %s")
        params.append(site_id)
    if line_id is not None:
        where.append("p.line_id = %s")
        params.append(line_id)
    return fetch_all(conn, _PLAN_SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY p.line_id, p.start_date", tuple(params))


@router.post("/line-plans/apply", response_model=list[PlanOut])
def apply_plan(body: PlanApply, user: TokenUser = Depends(can_configure), conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    """Seçili hatlara [start_date, end_date] için düzen atar (ya da planı kaldırır). Etkilenen hatların bütün kayıtlarını döner."""
    line_ids = sorted(set(body.line_ids))
    lines = {r["id"]: r["site_id"] for r in fetch_all(conn, f"""
        SELECT l.id, a.site_id FROM dbo.lines l JOIN dbo.areas a ON a.id = l.area_id WHERE l.id IN ({_in(line_ids)})""")}
    if missing := [i for i in line_ids if i not in lines]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Hat bulunamadı: {', '.join(map(str, missing))}")
    if body.pattern_id is not None:
        pattern = _pattern_or_404(conn, body.pattern_id)
        if any(site != pattern["site_id"] for site in lines.values()):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Çalışma düzeni ile hat aynı fabrikada olmalı")

    for line_id in line_ids:
        current = [PlanRow(r["start_date"], r["end_date"], r["pattern_id"], r["created_by"], r["created_at"]) for r in fetch_all(conn, """
            SELECT start_date, end_date, pattern_id, created_by, created_at FROM dbo.line_plans WITH (UPDLOCK, HOLDLOCK)
            WHERE line_id = %s""", (line_id,))]
        rows = apply_range(current, body.start_date, body.end_date, body.pattern_id, user.id)
        execute(conn, "DELETE FROM dbo.line_plans WHERE line_id = %s", (line_id,))
        for r in rows:
            execute(conn, """INSERT INTO dbo.line_plans (line_id, pattern_id, start_date, end_date, created_by, created_at)
                             VALUES (%s, %s, %s, %s, %s, COALESCE(%s, SYSUTCDATETIME()))""",
                    (line_id, r.pattern_id, r.start, r.end, r.created_by, r.created_at))
    conn.commit()
    return fetch_all(conn, _PLAN_SELECT + f" WHERE p.line_id IN ({_in(line_ids)}) ORDER BY p.line_id, p.start_date")
