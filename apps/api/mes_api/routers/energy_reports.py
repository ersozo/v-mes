"""Enerji raporu: tüketim, maliyet, demand, reaktif oranlar (ARCHITECTURE §14.3). Kaynak: energy_deltas_15m."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import pymssql
from fastapi import APIRouter, Depends, HTTPException, Query, status

from mes_api.db import fetch_all
from mes_api.deps import any_user, get_db
from mes_api.oee.calendar import to_local
from mes_api.oee.engine import periods
from mes_api.oee.repository import plant_timezone
from mes_api.oee.window import iso, resolve_window, utcnow
from mes_api.routers.definitions import read_settings
from mes_api.routers.reports import _csv
from mes_api.routers.utilities import electricity_prices, price_for

router = APIRouter(prefix="/api/energy", tags=["energy"], dependencies=[Depends(any_user)])

ReportPreset = Literal["today", "yesterday", "last_24h", "last_7_days", "this_month", "last_month", "this_year"]
ReportGroup = Literal["quarter", "hour", "day", "month"]
KWH = 100            # sayaç birimi 0,01 kWh / 0,01 kvarh
QUARTER = timedelta(minutes=15)
MAX_PERIODS = 800
HEATMAP_DAYS = 62
_ACTIVE, _IND, _CAP = "e_active_import", "e_reactive_q1", "e_reactive_q4"


def previous_start(preset: str | None, start: datetime, end: datetime, tz: ZoneInfo) -> datetime:
    """Karşılaştırma döneminin başı; önceki dönem her zaman ``start``'ta biter (takvim ayı/yılı uzunluğu korunur)."""
    d = to_local(start, tz).date()
    if preset in ("this_month", "last_month"):
        prev = (d - timedelta(days=1)).replace(day=1)
    elif preset == "this_year":
        prev = date(d.year - 1, 1, 1)
    elif preset in ("today", "yesterday"):
        prev = d - timedelta(days=1)
    elif preset == "last_7_days":
        prev = d - timedelta(days=7)
    else:
        return start - (end - start)
    return datetime.combine(prev, time(0), tzinfo=tz).astimezone(UTC).replace(tzinfo=None)


def comparable_end(prev_start: datetime, start: datetime, end: datetime, now: datetime) -> datetime:
    """Süren dönem, önceki dönemin yalnızca aynı uzunluktaki kısmıyla karşılaştırılır."""
    return start if end <= now else min(start, prev_start + max(timedelta(0), now - start))


@dataclass(frozen=True)
class PriceSegment:
    """Tek birim fiyatın geçerli olduğu yerel ay parçası. source ≠ month: fatura girilmemiş, önceki ayın fiyatı (tahmini)."""
    start: datetime
    end: datetime
    month: date
    price: float | None
    source: date | None


def price_segments(prices: dict[date, float], start: datetime, end: datetime, tz: ZoneInfo) -> list[PriceSegment]:
    out = []
    for p in periods(start, end, "month", tz):
        month = to_local(p.start, tz).date().replace(day=1)
        found = price_for(prices, month)
        out.append(PriceSegment(p.start, p.end, month, *(found or (None, None))))
    return out


def cost_of(rows: list[dict], segments: list[PriceSegment], gap: bool | None = None) -> tuple[float | None, float]:
    """(maliyet, fiyatı bilinmeyen kWh). Hiç fiyat yoksa maliyet None."""
    starts, cost, unpriced, priced = [s.start for s in segments], 0.0, 0.0, False
    for r in rows:
        if r["kind"] != _ACTIVE or (gap is not None and bool(r["is_gap"]) != gap):
            continue
        price, kwh = segments[bisect_right(starts, r["bucket_ts"]) - 1].price, r["delta"] / KWH
        if price is None:
            unpriced += kwh
        else:
            cost, priced = cost + kwh * price, True
    return (cost if priced else None), unpriced


def full_cost(rows: list[dict], segments: list[PriceSegment]) -> float | None:
    """Tüketimin tamamının fiyatı biliniyorsa maliyet; kısmi maliyet karşılaştırılamaz."""
    cost, unpriced = cost_of(rows, segments)
    return None if unpriced else cost


def covers(first: datetime | None, start: datetime, end: datetime) -> bool:
    """Ölçüm, önceki dönemin başından beri var mı (%5 pay)? Yoksa yüzde değişim yanıltıcı olur."""
    return first is not None and first <= start + (end - start) * 0.05


def top_level(meters: list[dict]) -> list[int]:
    """Toplama giren analizörler: aktif olup aktif bir üst sayacı bulunmayanlar (web lib/energy.ts topLevel ile aynı)."""
    active = {m["id"] for m in meters if m["is_active"]}
    return [m["id"] for m in meters if m["is_active"] and m["parent_id"] not in active]


def ratio(part: float, whole: float) -> float | None:
    return part / whole if whole > 0 else None


def _ids(ids: list[int]) -> str:
    return ",".join(str(int(i)) for i in ids) or "NULL"


def _floor(ts: datetime) -> datetime:
    return ts.replace(minute=ts.minute - ts.minute % 15, second=0, microsecond=0)


def _bucket(rows: list[dict], starts: list[datetime]) -> list[list[dict]]:
    out: list[list[dict]] = [[] for _ in starts]
    for r in rows:
        i = bisect_right(starts, r["bucket_ts"]) - 1
        if i >= 0:
            out[i].append(r)
    return out


def _sum(rows: list[dict], kind: str, gap: bool | None = None) -> float:
    return sum(r["delta"] for r in rows if r["kind"] == kind and (gap is None or bool(r["is_gap"]) == gap)) / KWH


def _peak(rows: list[dict]) -> tuple[float, datetime] | None:
    """En yüksek demand (15 dk ortalama kW) ve çeyreği; kesinti sonrası artışın zamanı belirsiz olduğundan sayılmaz."""
    best = max((r for r in rows if r["kind"] == _ACTIVE and not r["is_gap"]), key=lambda r: r["delta"], default=None)
    return None if best is None else (best["delta"] / KWH * 4, best["bucket_ts"])


def _heatmap(rows: list[dict], tz: ZoneInfo, start: datetime, end: datetime) -> list[dict]:
    """Yerel gün × saat tüketimi. Kesinti sonrası artış, zamanı belirsiz olduğundan dışarıda kalır."""
    cells: dict[date, list[float | None]] = {}
    d, last = to_local(start, tz).date(), to_local(end - timedelta(seconds=1), tz).date()
    while d <= last:
        cells[d] = [None] * 24
        d += timedelta(days=1)
    for r in rows:
        if r["kind"] == _ACTIVE and not r["is_gap"]:
            local = to_local(r["bucket_ts"], tz)
            hours = cells[local.date()]
            hours[local.hour] = (hours[local.hour] or 0.0) + r["delta"] / KWH
    return [{"date": k.isoformat(), "hours": v} for k, v in cells.items()]


def _tr(rows: list[dict]) -> list[dict]:
    """Türkçe Excel ondalık virgül bekler; nokta sayıyı metne veya tarihe çevirir."""
    return [{k: f"{v:.3f}".replace(".", ",") if isinstance(v, float) else v for k, v in r.items()} for r in rows]


@router.get("/report")
def report(
    preset: ReportPreset | None = None, from_: str | None = Query(default=None, alias="from"), to: str | None = None,
    site_id: int | None = None, meter_id: int | None = None, group_by: ReportGroup = "hour",
    format: Literal["json", "csv"] = "json", part: Literal["series", "meters"] = "series",  # noqa: A002
    conn: pymssql.Connection = Depends(get_db),
) -> object:
    """meter_id verilmezse toplam, üst sayacı olmayan aktif analizörlerden hesaplanır (çift sayım olmaz)."""
    tz, now = plant_timezone(conn), utcnow()
    start, end, label = resolve_window(preset, from_, to, tz, None, now)
    # Veri çeyrek saatliktir; aralık çeyreklere genişletilir
    start, end = _floor(start), _ceil(end)
    if start >= now:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Aralık henüz başlamadı")
    plist = [p for p in periods(start, end, group_by, tz) if p.start < now]
    if len(plist) > MAX_PERIODS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"çok fazla dönem ({len(plist)}); daha büyük bir dönem seçin")

    meters = fetch_all(conn, """SELECT id, code, name, parent_id, is_active, demand_limit_kw, site_id, machine_id FROM dbo.energy_meters
                                WHERE %(s)s IS NULL OR site_id = %(s)s ORDER BY sort_order, code""", {"s": site_id})
    by_id = {m["id"]: m for m in meters}
    if meter_id is not None and meter_id not in by_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Enerji analizörü bulunamadı")
    in_total = top_level(meters)
    scope = [meter_id] if meter_id is not None else in_total

    prev_start = previous_start(preset, start, end, tz)
    prev_end = comparable_end(prev_start, start, end, now)
    # Fiyat fabrikaya göre girilir; birden çok fabrikayı kapsayan toplamda tek fiyat yoktur
    price_site = site_id if site_id is not None else next(iter({by_id[i]["site_id"] for i in scope}), None) if len({by_id[i]["site_id"] for i in scope}) == 1 else None
    prices = electricity_prices(conn, price_site) if price_site is not None else {}
    segments, prev_segments = price_segments(prices, start, end, tz), price_segments(prices, prev_start, start, tz)
    quarters = """SELECT bucket_ts, kind, is_gap, SUM(delta) AS delta FROM dbo.energy_deltas_15m
                  WHERE meter_id IN ({ids}) AND bucket_ts >= %s AND bucket_ts < %s {extra} GROUP BY bucket_ts, kind, is_gap"""
    rows = fetch_all(conn, quarters.format(ids=_ids(scope), extra=""), (start, end))
    prev_rows = fetch_all(conn, quarters.format(ids=_ids(scope), extra=f"AND kind = '{_ACTIVE}'"), (prev_start, start))

    prev_plist = periods(prev_start, start, group_by, tz)
    prev_buckets = _bucket(prev_rows, [p.start for p in prev_plist])
    series = []
    for i, (p, bucket) in enumerate(zip(plist, _bucket(rows, [p.start for p in plist]), strict=True)):
        # Süren çeyreğin enerjisi henüz eksiktir; eğrinin sonunda sahte düşüş oluşturmasın
        kwh, peak = _sum(bucket, _ACTIVE), _peak([r for r in bucket if r["bucket_ts"] + QUARTER <= now])
        before = prev_buckets[i] if i < len(prev_buckets) else []
        series.append({
            "label": p.label, "from": iso(p.start), "to": iso(p.end),
            "kwh": kwh, "gap_kwh": _sum(bucket, _ACTIVE, True), "prev_kwh": _sum(before, _ACTIVE) if before else None,
            "cost": cost_of(bucket, segments)[0], "gap_cost": cost_of(bucket, segments, True)[0], "prev_cost": full_cost(before, prev_segments) if before else None,
            "max_demand_kw": peak[0] if peak else None,
            "inductive_kvarh": _sum(bucket, _IND), "capacitive_kvarh": _sum(bucket, _CAP),
            "inductive_ratio": ratio(_sum(bucket, _IND), kwh), "capacitive_ratio": ratio(_sum(bucket, _CAP), kwh),
        })

    first = {r["meter_id"]: r["ts"] for r in fetch_all(conn, f"""
        SELECT meter_id, MIN(bucket_ts) AS ts FROM dbo.energy_deltas_15m WHERE meter_id IN ({_ids(list(by_id))}) GROUP BY meter_id""")}
    table = _meter_table(conn, meters, set(in_total), (start, end), (prev_start, prev_end), segments, first)
    for m in table:
        m["prev_complete"] = covers(first.get(m["id"]), prev_start, prev_end)
    if format == "csv":
        if part == "meters":
            return _csv(_tr([{"kod": m["code"], "ad": m["name"], "tuketim_kwh": m["kwh"], "kesinti_sonrasi_kwh": m["gap_kwh"], "maliyet_tl": m["cost"],
                              "uretim_adet": m["production_count"], "kwh_adet": m["kwh_per_piece"],
                              "onceki_donem_kwh": m["prev_kwh"], "en_yuksek_demand_kw": m["max_demand_kw"],
                              "demand_zamani": _local_text(m["max_demand_ts"], tz), "sozlesme_gucu_kw": m["demand_limit_kw"],
                              "enduktif_oran": m["inductive_ratio"], "kapasitif_oran": m["capacitive_ratio"]} for m in table]), "enerji-analizorler.csv")
        return _csv(_tr([{"donem": s["label"], "tuketim_kwh": s["kwh"], "kesinti_sonrasi_kwh": s["gap_kwh"], "maliyet_tl": s["cost"], "onceki_donem_kwh": s["prev_kwh"],
                          "en_yuksek_demand_kw": s["max_demand_kw"], "enduktif_kvarh": s["inductive_kvarh"], "kapasitif_kvarh": s["capacitive_kvarh"],
                          "enduktif_oran": s["inductive_ratio"], "kapasitif_oran": s["capacitive_ratio"]} for s in series]), "enerji-tuketim.csv")

    kwh, peak, settings = _sum(rows, _ACTIVE), _peak(rows), read_settings(conn)
    comparable = [r for r in prev_rows if r["bucket_ts"] < prev_end]
    heat_end = min(end, now)
    cost, unpriced = cost_of(rows, segments)
    return {
        "window": {"from": iso(start), "to": iso(end), "label": label},
        "previous": {"from": iso(prev_start), "to": iso(prev_end)},
        "group_by": group_by,
        "summary": {
            "kwh": kwh, "gap_kwh": _sum(rows, _ACTIVE, True), "prev_kwh": _sum(comparable, _ACTIVE) if comparable else None,
            # Kapsamdaki bir analizör sonradan eklendiyse toplamlar da karşılaştırılamaz
            "prev_complete": all(covers(first[i], prev_start, prev_end) for i in scope if i in first) and any(i in first for i in scope),
            "max_demand_kw": peak[0] if peak else None, "max_demand_ts": iso(peak[1]) if peak else None,
            "cost": cost, "unpriced_kwh": unpriced, "prev_cost": full_cost(comparable, prev_segments) if comparable else None,
            # Ayrı bağlantıların sözleşme güçleri toplanıp eşzamanlı demand ile karşılaştırılamaz
            "demand_limit_kw": by_id[scope[0]]["demand_limit_kw"] if len(scope) == 1 else None,
            "inductive_kvarh": _sum(rows, _IND), "capacitive_kvarh": _sum(rows, _CAP),
            "inductive_ratio": ratio(_sum(rows, _IND), kwh), "capacitive_ratio": ratio(_sum(rows, _CAP), kwh),
        },
        "limits": {"inductive": settings.energy_inductive_limit_pct / 100, "capacitive": settings.energy_capacitive_limit_pct / 100},
        # Tüketimi olan ayların fiyatları; source_month ≠ month ise tahminidir
        "prices": [{"month": s.month.strftime("%Y-%m"), "unit_price": s.price, "source_month": s.source.strftime("%Y-%m") if s.source else None}
                   for s in segments if s.start < now and any(s.start <= r["bucket_ts"] < s.end and r["kind"] == _ACTIVE for r in rows)],
        "series": series,
        "heatmap": _heatmap(rows, tz, start, heat_end) if timedelta(days=1) < heat_end - start <= timedelta(days=HEATMAP_DAYS) else None,
        "meters": [{**m, "max_demand_ts": iso(m["max_demand_ts"])} for m in table],
    }


def _ceil(ts: datetime) -> datetime:
    """Yukarı yuvarlama."""
    f = _floor(ts)
    return f if f == ts else f + QUARTER


def _local_text(ts: datetime | None, tz: ZoneInfo) -> str | None:
    return to_local(ts, tz).strftime("%Y-%m-%d %H:%M") if ts else None


def _meter_table(conn: pymssql.Connection, meters: list[dict], in_total: set[int], window: tuple[datetime, datetime],
                 previous: tuple[datetime, datetime], segments: list[PriceSegment], first: dict[int, datetime]) -> list[dict]:
    ids = _ids([m["id"] for m in meters])
    sums = {(r["meter_id"], r["kind"]): r for r in fetch_all(conn, f"""
        SELECT meter_id, kind, SUM(delta) AS total, SUM(CASE WHEN is_gap = 1 THEN delta ELSE 0 END) AS gap FROM dbo.energy_deltas_15m
        WHERE meter_id IN ({ids}) AND bucket_ts >= %s AND bucket_ts < %s GROUP BY meter_id, kind""", window)}
    before = {r["meter_id"]: r["total"] / KWH for r in fetch_all(conn, f"""
        SELECT meter_id, SUM(delta) AS total FROM dbo.energy_deltas_15m
        WHERE meter_id IN ({ids}) AND kind = '{_ACTIVE}' AND bucket_ts >= %s AND bucket_ts < %s GROUP BY meter_id""", previous)}
    peaks = {r["meter_id"]: r for r in fetch_all(conn, f"""
        SELECT meter_id, bucket_ts, delta FROM (
            SELECT meter_id, bucket_ts, delta, ROW_NUMBER() OVER (PARTITION BY meter_id ORDER BY delta DESC, bucket_ts) AS rn
            FROM dbo.energy_deltas_15m
            WHERE meter_id IN ({ids}) AND kind = '{_ACTIVE}' AND is_gap = 0 AND bucket_ts >= %s AND bucket_ts < %s) x WHERE rn = 1""", window)}
    costs: dict[int, float] = {}
    if priced := [s for s in segments if s.price is not None]:
        values = ", ".join(["(CAST(%s AS datetime2(0)), CAST(%s AS datetime2(0)), CAST(%s AS float))"] * len(priced))
        costs = {r["meter_id"]: r["cost"] / KWH for r in fetch_all(conn, f"""
            SELECT d.meter_id, SUM(d.delta * p.price) AS cost FROM dbo.energy_deltas_15m d
            JOIN (VALUES {values}) p (s, e, price) ON d.bucket_ts >= p.s AND d.bucket_ts < p.e
            WHERE d.meter_id IN ({ids}) AND d.kind = '{_ACTIVE}' GROUP BY d.meter_id""", tuple(v for s in priced for v in (s.start, s.end, s.price)))}
    # Parça başına enerji: ikisi de yalnızca hem analizörün hem makinenin ölçüldüğü süreden (biri sonradan eklenmiş olabilir)
    pieces: dict[int, int] = {}
    piece_kwh: dict[int, float] = {}
    machine_ids = _ids(sorted({m["machine_id"] for m in meters if m["machine_id"]}))
    produced = {r["machine_id"]: r["ts"] for r in fetch_all(conn, f"""
        SELECT machine_id, MIN(bucket_ts) AS ts FROM dbo.counter_deltas_1m WHERE machine_id IN ({machine_ids}) GROUP BY machine_id""")}
    if linked := [(m["id"], m["machine_id"], max(window[0], first[m["id"]], _floor(produced[m["machine_id"]])))
                  for m in meters if m["machine_id"] in produced and m["id"] in first]:
        values = ", ".join(["(CAST(%s AS int), CAST(%s AS int), CAST(%s AS datetime2(0)))"] * len(linked))
        pieces = {r["meter_id"]: int(r["n"]) for r in fetch_all(conn, f"""
            SELECT l.meter_id, SUM(c.delta) AS n FROM (VALUES {values}) l (meter_id, machine_id, s)
            JOIN dbo.counter_deltas_1m c ON c.machine_id = l.machine_id AND c.bucket_ts >= l.s AND c.bucket_ts < %s
            WHERE c.role IN ('total_count', 'total_gap') GROUP BY l.meter_id""", (*(v for x in linked for v in x), window[1]))}
        piece_kwh = {r["meter_id"]: r["n"] / KWH for r in fetch_all(conn, f"""
            SELECT l.meter_id, SUM(d.delta) AS n FROM (VALUES {values}) l (meter_id, machine_id, s)
            JOIN dbo.energy_deltas_15m d ON d.meter_id = l.meter_id AND d.bucket_ts >= l.s AND d.bucket_ts < %s
            WHERE d.kind = '{_ACTIVE}' GROUP BY l.meter_id""", (*(v for x in linked for v in x), window[1]))}
    out = []
    for m in meters:
        active, peak = sums.get((m["id"], _ACTIVE)), peaks.get(m["id"])
        if active is None and not m["is_active"]:
            continue
        total = lambda kind: sums[(m["id"], kind)]["total"] / KWH if (m["id"], kind) in sums else 0.0  # noqa: B023, E731
        kwh = total(_ACTIVE)
        out.append({**m, "in_total": m["id"] in in_total, "kwh": kwh, "gap_kwh": active["gap"] / KWH if active else 0.0, "prev_kwh": before.get(m["id"]),
                    "cost": costs.get(m["id"]), "production_count": pieces.get(m["id"]), "kwh_per_piece": ratio(piece_kwh[m["id"]], pieces.get(m["id"], 0)) if m["id"] in piece_kwh else None,
                    "max_demand_kw": peak["delta"] / KWH * 4 if peak else None, "max_demand_ts": peak["bucket_ts"] if peak else None,
                    "inductive_ratio": ratio(total(_IND), kwh), "capacitive_ratio": ratio(total(_CAP), kwh)})
    return out
