"""OEE ve raporlar için veritabanı okumaları."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pymssql
from fastapi import HTTPException, status

from mes_api.db import fetch_all, fetch_one
from mes_api.oee.calendar import PlannedStopDef, PlanRange, PlantPlan, ShiftDef, shift_instances, to_local
from mes_api.oee.engine import Downtime, MachineData, OrderRun

Scope = str  # "plant" | "site" | "area" | "line" | "machine"


@dataclass(frozen=True)
class MachineInfo:
    id: int
    code: str
    name: str
    line_id: int
    line_name: str
    area_id: int
    area_name: str
    site_id: int
    scrap_source: str


def plant_timezone(conn: pymssql.Connection) -> ZoneInfo:
    row = fetch_one(conn, "SELECT value FROM dbo.plant_settings WHERE [key] = 'timezone'")
    return ZoneInfo(row["value"] if row else "Europe/Istanbul")


def _time(v) -> time:
    """pymssql TIME kolonlarını sürücü/TDS sürümüne göre time veya str döndürebilir."""
    return v if isinstance(v, time) else time.fromisoformat(str(v)[:8])


def load_shifts(conn: pymssql.Connection, site_id: int | None = None) -> list[ShiftDef]:
    """Vardiyaların bütün sürümleri (site_id verilirse yalnızca o fabrikanınkiler)."""
    where, params = ("WHERE s.site_id = %s", (site_id,)) if site_id is not None else ("", None)
    versions = fetch_all(conn, f"""
        SELECT v.id AS version_id, s.id, s.site_id, s.name, v.valid_from, v.start_local, v.end_local, v.days_mask
        FROM dbo.shift_versions v JOIN dbo.shifts s ON s.id = v.shift_id {where}""", params)
    stops = fetch_all(conn, "SELECT shift_version_id, name, start_local, duration_minutes FROM dbo.planned_stop_definitions")
    by_version: dict[int, list[PlannedStopDef]] = defaultdict(list)
    for st in stops:
        by_version[st["shift_version_id"]].append(PlannedStopDef(st["name"], _time(st["start_local"]), st["duration_minutes"]))
    return [ShiftDef(v["id"], v["name"], _time(v["start_local"]), _time(v["end_local"]), v["days_mask"],
                     tuple(by_version[v["version_id"]]), v["site_id"], v["valid_from"]) for v in versions]


def load_line_sites(conn: pymssql.Connection) -> dict[int, int]:
    rows = fetch_all(conn, "SELECT l.id, a.site_id FROM dbo.lines l JOIN dbo.areas a ON a.id = l.area_id")
    return {r["id"]: r["site_id"] for r in rows}


def load_line_plans(conn: pymssql.Connection, first: date, last: date) -> dict[int, list[PlanRange]]:
    """[first, last] yerel günleriyle kesişen hat planı kayıtları, düzenlerinin vardiyalarıyla."""
    rows = fetch_all(conn, """
        SELECT p.line_id, p.start_date, p.end_date, p.pattern_id, ps.shift_id
        FROM dbo.line_plans p LEFT JOIN dbo.work_pattern_shifts ps ON ps.pattern_id = p.pattern_id
        WHERE p.start_date <= %s AND (p.end_date IS NULL OR p.end_date >= %s)""", (last, first))
    ranges: dict[tuple, set[int]] = defaultdict(set)
    for r in rows:
        ids = ranges[(r["line_id"], r["start_date"], r["end_date"])]   # boş düzen (üretim yok) de bir kayıttır
        if r["shift_id"] is not None:
            ids.add(r["shift_id"])
    out: dict[int, list[PlanRange]] = defaultdict(list)
    for (line_id, start, end), ids in ranges.items():
        out[line_id].append(PlanRange(start, end, frozenset(ids)))
    return dict(out)


def load_plant_plan(conn: pymssql.Connection, start: datetime, end: datetime, tz: ZoneInfo | None = None) -> PlantPlan:
    """[start, end) için hat bazında vardiya planı (bütün fabrikalar)."""
    tz = tz or plant_timezone(conn)
    instances = shift_instances(load_shifts(conn), start, end, tz)
    first, last = to_local(start, tz).date() - timedelta(days=1), to_local(end, tz).date()
    return PlantPlan(instances, load_line_sites(conn), load_line_plans(conn, first, last))


def scope_site(conn: pymssql.Connection, scope: Scope, scope_id: int | None) -> int | None:
    """Kapsamın fabrikası. Tüm kurulum kapsamında birden çok fabrika varsa None (vardiya bazlı görünüm fabrika seçimi ister)."""
    if scope == "plant":
        rows = fetch_all(conn, "SELECT id FROM dbo.sites")
        return rows[0]["id"] if len(rows) == 1 else None
    sql = {
        "site": "SELECT id AS site_id FROM dbo.sites WHERE id = %s",
        "area": "SELECT site_id FROM dbo.areas WHERE id = %s",
        "line": "SELECT a.site_id FROM dbo.lines l JOIN dbo.areas a ON a.id = l.area_id WHERE l.id = %s",
        "machine": "SELECT a.site_id FROM dbo.machines m JOIN dbo.lines l ON l.id = m.line_id JOIN dbo.areas a ON a.id = l.area_id WHERE m.id = %s",
    }.get(scope)
    if sql is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "scope: plant, site, area, line veya machine olmalı")
    if scope_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f'"{scope}" kapsamı için id gerekli')
    row = fetch_one(conn, sql, (scope_id,))
    if row is None:
        label = {"site": "Fabrika", "area": "Alan", "line": "Hat", "machine": "Makine"}[scope]
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} bulunamadı")
    return row["site_id"]


def resolve_machines(conn: pymssql.Connection, scope: Scope, scope_id: int | None) -> list[MachineInfo]:
    base = """
        SELECT m.id, m.code, m.name, m.line_id, l.name AS line_name, l.area_id, a.name AS area_name, a.site_id, m.scrap_source
        FROM dbo.machines m JOIN dbo.lines l ON l.id = m.line_id JOIN dbo.areas a ON a.id = l.area_id"""
    if scope == "plant":
        rows = fetch_all(conn, base + " JOIN dbo.sites st ON st.id = a.site_id WHERE m.is_active = 1"
                               " ORDER BY st.sort_order, st.id, a.sort_order, l.sort_order, m.sort_order, m.code")
    else:
        if scope_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f'"{scope}" kapsamı için id gerekli')
        column = {"site": "a.site_id", "area": "l.area_id", "line": "m.line_id", "machine": "m.id"}.get(scope)
        if column is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "scope: plant, site, area, line veya machine olmalı")
        active = "" if scope == "machine" else " AND m.is_active = 1"
        rows = fetch_all(conn, base + f" WHERE {column} = %s{active} ORDER BY a.sort_order, l.sort_order, m.sort_order, m.code", (scope_id,))
        if scope == "machine" and not rows:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Makine bulunamadı")
    return [MachineInfo(**r) for r in rows]


def _in(ids: list[int]) -> str:
    return ", ".join(str(int(i)) for i in ids)   # tamsayılar; enjeksiyon riski yok


def load_machine_data(conn: pymssql.Connection, machines: list[MachineInfo], start: datetime, end: datetime) -> dict[int, MachineData]:
    if not machines:
        return {}
    ids = _in([m.id for m in machines])
    rng = {"start": start, "end": end}

    data = {
        m.id: MachineData(m.id, m.scrap_source, [], [], {}, {}, [], [], {}) for m in machines
    }
    for r in fetch_all(conn, f"""
            SELECT machine_id, start_ts, end_ts FROM dbo.machine_state_intervals
            WHERE machine_id IN ({ids}) AND start_ts < %(end)s AND (end_ts IS NULL OR end_ts > %(start)s)""", rng):
        data[r["machine_id"]].state_intervals.append((r["start_ts"], r["end_ts"]))

    for r in fetch_all(conn, f"""
            SELECT d.machine_id, d.start_ts, d.end_ts, d.reason_id, dr.category
            FROM dbo.downtime_logs d LEFT JOIN dbo.downtime_reasons dr ON dr.id = d.reason_id
            WHERE d.machine_id IN ({ids}) AND d.start_ts < %(end)s AND (d.end_ts IS NULL OR d.end_ts > %(start)s)""", rng):
        data[r["machine_id"]].downtimes.append(Downtime(r["start_ts"], r["end_ts"], r["category"], r["reason_id"]))

    for r in fetch_all(conn, f"""
            SELECT machine_id, bucket_ts, role, delta FROM dbo.counter_deltas_1m
            WHERE machine_id IN ({ids}) AND bucket_ts >= %(start)s AND bucket_ts < %(end)s""", rng):
        d = data[r["machine_id"]]
        target = {"total_count": d.total_buckets, "scrap_count": d.scrap_buckets,
                  "total_gap": d.gap_total_buckets, "scrap_gap": d.gap_scrap_buckets}[r["role"]]
        target[r["bucket_ts"]] = int(r["delta"])

    for r in fetch_all(conn, f"""
            SELECT machine_id, ts, qty FROM dbo.manual_scrap_entries
            WHERE machine_id IN ({ids}) AND ts >= %(start)s AND ts < %(end)s""", rng):
        data[r["machine_id"]].manual_scrap.append((r["ts"], r["qty"]))

    for r in fetch_all(conn, f"""
            SELECT r.machine_id, r.start_ts, r.end_ts, o.product_id
            FROM dbo.production_order_runs r JOIN dbo.production_orders o ON o.id = r.production_order_id
            WHERE r.machine_id IN ({ids}) AND r.start_ts < %(end)s AND (r.end_ts IS NULL OR r.end_ts > %(start)s)""", rng):
        data[r["machine_id"]].order_runs.append(OrderRun(r["start_ts"], r["end_ts"], r["product_id"]))

    for r in fetch_all(conn, f"SELECT machine_id, product_id, ideal_cycle_seconds FROM dbo.product_machine_rates WHERE machine_id IN ({ids})"):
        data[r["machine_id"]].ideal_cycle_by_product[r["product_id"]] = float(r["ideal_cycle_seconds"])

    return data
