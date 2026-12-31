"""Enerji analizörleri: tanımlar ve son durum (ARCHITECTURE §14.3).

Analizörü PLC okur ve bir DB'ye yazar; bu yüzden tanım, PLC adresi + DB numarası + başlangıç ofseti + düzenden oluşur.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import pymssql
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from mes_api import crud
from mes_api.db import fetch_all, fetch_one
from mes_api.deps import any_user, can_configure, get_db
from mes_api.energy import Layout, meter_addresses
from mes_api.oee.calendar import to_local
from mes_api.oee.repository import plant_timezone
from mes_api.oee.window import iso, resolve_window, utcnow
from mes_api.plc import AddressError, parse_s7_address
from mes_api.routers.hierarchy import HOST, Name, Slug, resolve_edge, resolve_site
from mes_api.types import UtcDatetime

router = APIRouter(prefix="/api/energy", tags=["energy"])

Host = Annotated[str, Field(pattern=HOST, max_length=253, description="PLC'nin IP adresi veya ana bilgisayar adı")]
Port = Annotated[int, Field(ge=1, le=65535)]
Rack = Annotated[int, Field(ge=0, le=7)]
Slot = Annotated[int, Field(ge=0, le=31)]
PollMs = Annotated[int, Field(ge=1000, le=60000)]
DbNumber = Annotated[int, Field(ge=1, le=65535)]
MeterIndex = Annotated[int, Field(ge=1, le=409, description="DB_Energy.Meter[n]")]
DbOffset = Annotated[int, Field(ge=0, le=65534, multiple_of=2, description="Yapının DB içindeki başlangıç baytı")]
EnergyUnit = Literal["Wh", "kWh"]
PowerUnit = Literal["W", "kW"]
StatusOk = Annotated[int, Field(ge=0, le=65535, description="Haberleşme sağlıklıyken status değeri; boşsa status değerlendirilmez")]
EnergyAddress = Annotated[str, Field(max_length=32, description="Tüketim sayacı yapının dışındaysa S7 adresi")]
MaxPower = Annotated[int, Field(ge=1, le=1_000_000, description="Bu gücün üstüne karşılık gelen sayaç sıçraması tüketim sayılmaz")]
DemandLimit = Annotated[int, Field(ge=1, le=1_000_000, description="Sözleşme gücü (kW)")]
# ok | plc_offline (PLC okunamıyor) | comm_error (PLC analizörü okuyamıyor) | off (analizör enerjisiz; hata yok) |
# stale (ölçüm yenilenmiyor) | no_data | inactive
MeterState = Literal["ok", "plc_offline", "comm_error", "off", "stale", "no_data", "inactive"]


class MeterIn(BaseModel):
    code: Slug
    name: Name
    site_id: int | None = None      # verilmezse makinenin fabrikası veya kurulumdaki tek fabrika
    machine_id: int | None = None
    parent_id: int | None = None
    model: str | None = Field(default=None, max_length=100)
    is_active: bool = True
    sort_order: int = 0
    max_power_kw: MaxPower = 5000
    demand_limit_kw: DemandLimit | None = None
    edge_id: int | None = None
    host: Host
    port: Port = 102
    rack: Rack = 0
    slot: Slot = 1
    poll_ms: PollMs = 5000
    db_number: DbNumber
    meter_index: MeterIndex = 1
    db_offset: DbOffset = 0
    layout: Layout = "vmes"
    # Yalnızca energy_suite: birimler orada zorunludur (yanlış birim tüketimi 1000 kat saptırır)
    energy_unit: EnergyUnit | None = None
    power_unit: PowerUnit | None = None
    status_ok: StatusOk | None = None
    energy_address: EnergyAddress | None = None


class MeterPatch(BaseModel):
    """Kod (MQTT kimliği) ve fabrika değiştirilemez. _NULLABLE alanları null ile temizlenir."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    machine_id: int | None = None
    parent_id: int | None = None
    model: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None
    sort_order: int | None = None
    max_power_kw: MaxPower | None = None
    demand_limit_kw: DemandLimit | None = None
    edge_id: int | None = None
    host: Host | None = None
    port: Port | None = None
    rack: Rack | None = None
    slot: Slot | None = None
    poll_ms: PollMs | None = None
    db_number: DbNumber | None = None
    meter_index: MeterIndex | None = None
    db_offset: DbOffset | None = None
    layout: Layout | None = None
    energy_unit: EnergyUnit | None = None
    power_unit: PowerUnit | None = None
    status_ok: StatusOk | None = None
    energy_address: EnergyAddress | None = None


_NULLABLE = {"machine_id", "parent_id", "model", "demand_limit_kw", "energy_unit", "power_unit", "status_ok", "energy_address"}
_SUITE_ONLY = ("energy_unit", "power_unit", "status_ok", "energy_address")


class MeterOut(BaseModel):
    id: int
    code: str
    name: str
    site_id: int
    machine_id: int | None
    machine_code: str | None
    parent_id: int | None
    model: str | None
    is_active: bool
    sort_order: int
    max_power_kw: int
    demand_limit_kw: int | None
    edge_id: int
    edge_code: str
    host: str
    port: int
    rack: int
    slot: int
    poll_ms: int
    db_number: int
    meter_index: int
    db_offset: int
    layout: Layout
    energy_unit: EnergyUnit | None
    power_unit: PowerUnit | None
    status_ok: int | None
    energy_address: str | None
    state: MeterState
    error_code: int | None
    last_seen_ts: UtcDatetime | None
    last_update_ts: UtcDatetime | None
    # Son geçerli ölçüm; enerji sayaçları 0,01 kWh / 0,01 kvarh
    values: dict[str, float] | None


_SELECT = """
SELECT em.id, em.code, em.name, em.site_id, em.machine_id, m.code AS machine_code, em.parent_id, em.model, em.is_active, em.sort_order,
       em.max_power_kw, em.demand_limit_kw, em.edge_id, e.code AS edge_code, em.host, em.port, em.rack, em.slot, em.poll_ms, em.db_number, em.meter_index,
       em.db_offset, em.layout, em.energy_unit, em.power_unit, em.status_ok, em.energy_address,
       st.plc_online, st.comm_ok, st.error_code, st.last_seen_ts, st.last_update_ts, st.values_json, SYSUTCDATETIME() AS now_ts
FROM dbo.energy_meters em
JOIN dbo.edges e ON e.id = em.edge_id
LEFT JOIN dbo.machines m ON m.id = em.machine_id
LEFT JOIN dbo.energy_meter_status st ON st.meter_id = em.id
"""


def meter_state(is_active: bool, poll_ms: int, plc_online: bool | None, comm_ok: bool | None,
                last_seen: datetime | None, last_update: datetime | None, now: datetime, zero_means_off: bool = False) -> MeterState:
    if not is_active:
        return "inactive"
    if plc_online is None:
        return "no_data"
    timeout = timedelta(milliseconds=max(3 * poll_ms, 30_000))
    if not plc_online or last_seen is None or now - last_seen > timeout:
        return "plc_offline"
    if not comm_ok:
        return "off" if zero_means_off else "comm_error"
    # PLC analizörü edge'in okumasından seyrek okuyabilir; en az 2 dk tanınır
    if last_update is None or now - last_update > max(timeout, timedelta(minutes=2)):
        return "stale"
    return "ok"


def _out(row: dict) -> dict:
    plc_online, comm_ok, now, raw = (row.pop(k) for k in ("plc_online", "comm_ok", "now_ts", "values_json"))
    # Energy Suite: status comm_ok'u bozmuyorken ölçüm geçersizse gerilim ve frekans 0'dır (akış üreticisi).
    # 16#FFFF Siemens'in başlangıç değeridir; bazı PLC'lerde veri düzgünken de değişmez, hata sayılmaz
    off = row["layout"] == "energy_suite" and row["error_code"] in (0, 0xFFFF) and row["status_ok"] in (None, row["error_code"])
    return {**row, "values": json.loads(raw) if raw else None,
            "state": meter_state(row["is_active"], row["poll_ms"], plc_online, comm_ok, row["last_seen_ts"], row["last_update_ts"], now, off)}


def _get(conn: pymssql.Connection, meter_id: int) -> dict:
    row = fetch_one(conn, _SELECT + " WHERE em.id = %s", (meter_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Enerji analizörü bulunamadı")
    return _out(row)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)


def _source(data: dict) -> dict:
    """PLC kaynağını denetler; düzene ait olmayan alanlar temizlenmiş hâliyle döner."""
    if data["layout"] == "vmes":
        clean = dict.fromkeys(_SUITE_ONLY)
    else:
        if not data["energy_unit"] or not data["power_unit"]:
            raise _unprocessable("Energy Suite düzeninde enerji ve güç birimi seçilmeli")
        clean = {k: data[k] for k in _SUITE_ONLY}
        clean["energy_address"] = (clean["energy_address"] or "").strip() or None
    try:
        if clean["energy_address"]:
            a = parse_s7_address(clean["energy_address"])
            if a.type not in ("LREAL", "DWORD", "DINT") or a.count:
                raise _unprocessable("Endeks adresi LREAL, DWORD veya DINT olmalı (ör. DB120,LREAL2538)")
            clean["energy_address"] = a.format()
        for _, address in meter_addresses(data["db_number"], data["meter_index"], data["db_offset"], data["layout"], clean["energy_address"]):
            if parse_s7_address(address).byte_range()[1] > 65536:
                raise AddressError("Analizör yapısı DB sınırını (65536 bayt) aşıyor")
    except AddressError as e:
        raise _unprocessable(str(e)) from e
    return clean


def _machine_site(conn: pymssql.Connection, machine_id: int) -> int:
    row = fetch_one(conn, """SELECT a.site_id FROM dbo.machines m JOIN dbo.lines l ON l.id = m.line_id
                             JOIN dbo.areas a ON a.id = l.area_id WHERE m.id = %s""", (machine_id,))
    if row is None:
        raise _unprocessable("Seçilen makine bulunamadı")
    return int(row["site_id"])


def _check_parent(conn: pymssql.Connection, parent_id: int, site_id: int, meter_id: int | None = None) -> None:
    """Üst sayaç aynı fabrikada olmalı ve döngü oluşturmamalı."""
    seen: set[int] = set()
    current: int | None = parent_id
    while current is not None and current not in seen:
        if current == meter_id:
            raise _unprocessable("Üst sayaç seçimi döngü oluşturuyor")
        seen.add(current)
        row = fetch_one(conn, "SELECT site_id, parent_id FROM dbo.energy_meters WHERE id = %s", (current,))
        if row is None:
            raise _unprocessable("Seçilen üst sayaç bulunamadı")
        if row["site_id"] != site_id:
            raise _unprocessable("Üst sayaç aynı fabrikada olmalı")
        current = row["parent_id"]


@router.get("/meters", response_model=list[MeterOut], dependencies=[Depends(any_user)])
def list_meters(site_id: int | None = None, machine_id: int | None = None, conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    where = [(c, v) for c, v in (("em.site_id = %s", site_id), ("em.machine_id = %s", machine_id)) if v is not None]
    sql = _SELECT + (" WHERE " + " AND ".join(c for c, _ in where) if where else "") + " ORDER BY em.sort_order, em.code"
    return [_out(r) for r in fetch_all(conn, sql, tuple(v for _, v in where))]


@router.get("/meters/{meter_id}", response_model=MeterOut, dependencies=[Depends(any_user)])
def get_meter(meter_id: int, conn: pymssql.Connection = Depends(get_db)) -> dict:
    return _get(conn, meter_id)


Preset = Literal["today", "yesterday", "last_24h", "last_7_days", "this_month"]
KWH = 100   # sayaç birimi 0,01 kWh / 0,01 kvarh
_HISTORY = ("p_total", "q_total", "s_total", "u_l1n", "u_l2n", "u_l3n", "i_l1", "i_l2", "i_l3")


@router.get("/consumption", dependencies=[Depends(any_user)])
def consumption(preset: Preset = "today", site_id: int | None = None, conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Analizör başına dönem tüketimi. gap_kwh: veri kesintisinde biriken, zamanı belirsiz kısım (kwh'a dahildir)."""
    start, end, label = resolve_window(preset, None, None, plant_timezone(conn), None)
    rows = fetch_all(conn, """
        SELECT d.meter_id, SUM(d.delta) AS total, SUM(CASE WHEN d.is_gap = 1 THEN d.delta ELSE 0 END) AS gap
        FROM dbo.energy_deltas_15m d JOIN dbo.energy_meters em ON em.id = d.meter_id
        WHERE d.kind = 'e_active_import' AND d.bucket_ts >= %(s)s AND d.bucket_ts < %(e)s AND (%(site)s IS NULL OR em.site_id = %(site)s)
        GROUP BY d.meter_id""", {"s": start, "e": end, "site": site_id})
    return {"window": {"from": iso(start), "to": iso(end), "label": label},
            "meters": [{"meter_id": r["meter_id"], "kwh": r["total"] / KWH, "gap_kwh": r["gap"] / KWH} for r in rows]}


def _local_start(ts: datetime, tz, daily: bool) -> datetime:
    """Çeyreğin ait olduğu yerel saatin/günün başlangıcı (UTC)."""
    local = to_local(ts, tz).replace(minute=0, second=0, microsecond=0)
    if daily:
        local = local.replace(hour=0)
    return local.astimezone(UTC).replace(tzinfo=None)


@router.get("/meters/{meter_id}/history", dependencies=[Depends(any_user)])
def history(meter_id: int, preset: Preset = "today", max_points: int = Query(default=360, ge=10, le=2000),
            conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Ölçüm eğrileri (en fazla max_points nokta) ve tüketim (≤ 2 gün: saatlik, uzunu: günlük)."""
    _get(conn, meter_id)
    tz = plant_timezone(conn)
    start, end, label = resolve_window(preset, None, None, tz, None)
    end_data = max(start + timedelta(minutes=1), min(end, utcnow()))
    minutes = max(1, -(-int((end_data - start).total_seconds()) // (60 * max_points)))
    # Dakikalar örnek sayısıyla ağırlıklanır; ölçülmeyen değer (NULL) ağırlığa girmez
    avgs = ", ".join(f"SUM({c} * samples) / NULLIF(SUM(CASE WHEN {c} IS NOT NULL THEN samples END), 0) AS {c}" for c in _HISTORY)
    samples = fetch_all(conn, f"""
        SELECT DATEADD(minute, b.n * %(step)s, %(s)s) AS ts, {avgs}, MAX(p_total_max) AS p_total_max
        FROM dbo.energy_samples_1m CROSS APPLY (SELECT DATEDIFF(minute, %(s)s, bucket_ts) / %(step)s AS n) b
        WHERE meter_id = %(m)s AND bucket_ts >= %(s)s AND bucket_ts < %(e)s
        GROUP BY b.n ORDER BY b.n""", {"m": meter_id, "s": start, "e": end, "step": minutes})
    deltas = fetch_all(conn, """
        SELECT bucket_ts, kind, is_gap, delta FROM dbo.energy_deltas_15m
        WHERE meter_id = %s AND bucket_ts >= %s AND bucket_ts < %s ORDER BY bucket_ts""", (meter_id, start, end))
    daily = end - start > timedelta(days=2)
    bars: dict[datetime, dict[str, float]] = {}
    totals = dict.fromkeys(("kwh", "gap_kwh", "export_kwh", "inductive_kvarh", "capacitive_kvarh", "production_count"), 0.0)
    demand: float | None = None
    keys = {"e_active_export": "export_kwh", "e_reactive_q1": "inductive_kvarh", "e_reactive_q4": "capacitive_kvarh"}
    for r in deltas:
        value = r["delta"] / KWH
        if r["kind"] == "production_count":
            totals["production_count"] += r["delta"]
        elif r["kind"] in keys:
            totals[keys[r["kind"]]] += value
        else:
            bar = bars.setdefault(_local_start(r["bucket_ts"], tz, daily), {"kwh": 0.0, "gap_kwh": 0.0})
            totals["kwh"] += value
            if r["is_gap"]:
                bar["gap_kwh"] += value
                totals["gap_kwh"] += value
            else:
                bar["kwh"] += value
                demand = max(demand or 0.0, value * 4)   # 15 dk ortalama güç
    if bars:   # verisi olmayan saat/gün de eksende yer tutsun
        t = start
        while t < end_data:
            bars.setdefault(_local_start(t, tz, daily), {"kwh": 0.0, "gap_kwh": 0.0})
            t += timedelta(hours=1)
    return {
        "window": {"from": iso(start), "to": iso(end), "label": label},
        "step_minutes": minutes,
        "samples": [{**r, "ts": iso(r["ts"])} for r in samples],
        "consumption_unit": "day" if daily else "hour",
        "consumption": [{"ts": iso(t), **v} for t, v in sorted(bars.items())],   # kwh burada kesinti payını içermez
        "totals": {**totals, "max_demand_kw": demand},
    }


@router.post("/meters", response_model=MeterOut, status_code=201, dependencies=[Depends(can_configure)])
def create_meter(body: MeterIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    data = body.model_dump()
    data.update(_source(data))
    machine_site = _machine_site(conn, body.machine_id) if body.machine_id is not None else None
    data["site_id"] = resolve_site(conn, body.site_id if body.site_id is not None else machine_site)
    if machine_site is not None and machine_site != data["site_id"]:
        raise _unprocessable("Makine seçilen fabrikada değil")
    if body.parent_id is not None:
        _check_parent(conn, body.parent_id, data["site_id"])
    data["edge_id"] = resolve_edge(conn, body.edge_id)
    new_id = crud.insert(conn, "energy_meters", data)
    conn.commit()
    return _get(conn, new_id)


@router.patch("/meters/{meter_id}", response_model=MeterOut, dependencies=[Depends(can_configure)])
def update_meter(meter_id: int, body: MeterPatch, conn: pymssql.Connection = Depends(get_db)) -> dict:
    current = _get(conn, meter_id)
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in _NULLABLE}
    if changes.get("machine_id") is not None and _machine_site(conn, changes["machine_id"]) != current["site_id"]:
        raise _unprocessable("Makine analizörün fabrikasında değil")
    if changes.get("parent_id") is not None:
        _check_parent(conn, changes["parent_id"], current["site_id"], meter_id)
    if "edge_id" in changes:
        resolve_edge(conn, changes["edge_id"])
    changes.update(_source({**current, **changes}))
    crud.update(conn, "energy_meters", meter_id, changes, touch_updated_at=True)
    conn.commit()
    return _get(conn, meter_id)


@router.delete("/meters/{meter_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_meter(meter_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    """Ölçüm geçmişi veya alt sayacı olan analizör silinemez (409); is_active=false yapın."""
    _get(conn, meter_id)
    used = fetch_one(conn, """
        SELECT CASE WHEN EXISTS (SELECT 1 FROM dbo.energy_deltas_15m WHERE meter_id = %(m)s)
                      OR EXISTS (SELECT 1 FROM dbo.energy_samples_1m WHERE meter_id = %(m)s) THEN 1 ELSE 0 END AS history,
               (SELECT COUNT(*) FROM dbo.energy_meters WHERE parent_id = %(m)s) AS children""", {"m": meter_id})
    if used["history"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "Analizörün ölçüm geçmişi var; silmek yerine pasifleştirin")
    if used["children"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "Analizöre bağlı alt sayaçlar var; önce onların üst sayacını değiştirin")
    crud.delete(conn, "energy_meters", meter_id, "Enerji analizörü")
    conn.commit()
    return Response(status_code=204)
