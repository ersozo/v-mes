"""OEE ve raporlama uç noktaları. Tüm zamanlar UTC (ISO-8601, "Z") döner; dönem etiketleri fabrika yerel saatidir."""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal

import pymssql
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from mes_api.db import fetch_all, fetch_one
from mes_api.deps import any_user, get_db
from mes_api.oee import intervals as iv
from mes_api.oee.calendar import PlantPlan, shift_instances, to_local
from mes_api.oee.engine import OeeResult, compute, periods
from mes_api.oee.repository import (
    MachineInfo, load_line_plans, load_line_sites, load_machine_data, load_shifts, plant_timezone, resolve_machines, scope_site,
)
from mes_api.oee.window import iso, resolve_window, utcnow
from mes_api.plc import TagDefinition

router = APIRouter(prefix="/api", tags=["reports"], dependencies=[Depends(any_user)])

ScopeT = Literal["plant", "site", "area", "line", "machine"]
# İstasyon çevrimi bu sayıdan az parçada hesaplanmaz
STATION_MIN_PARTS = 5
GroupBy = Literal["none", "hour", "shift", "day", "week"]
MAX_PERIODS = 1000


class Ctx:
    """Bir rapor isteğinin ortak girdileri."""

    def __init__(self, conn, scope, scope_id, preset, start, end):
        self.conn = conn
        self.tz = plant_timezone(conn)
        self.now = utcnow()
        # Kapsamın fabrikası; birden çok fabrikayı kapsıyorsa None (vardiya ön ayarı/gruplaması kullanılamaz)
        self.site_id = scope_site(conn, scope, scope_id)
        shifts = load_shifts(conn)
        site_shifts = [s for s in shifts if s.site_id == self.site_id] if self.site_id is not None else None
        self.start, self.end, self.window_label = resolve_window(preset, start, end, self.tz, site_shifts, self.now)
        self.machines = resolve_machines(conn, scope, scope_id)
        # Bütün fabrikaların vardiya örnekleri (hat planı için); dönem/bant gösterimi yalnızca kapsamın fabrikasınınkini kullanır
        instances = shift_instances(shifts, self.start, self.end, self.tz)
        self.instances = [i for i in instances if i.site_id == self.site_id]
        first, last = to_local(self.start, self.tz).date() - timedelta(days=1), to_local(self.end, self.tz).date()
        # Hat bazında plan: her makine hattının o gün çalıştığı vardiyalarda planlı süreye sahiptir
        self.plan = PlantPlan(instances, load_line_sites(conn), load_line_plans(conn, first, last))

    def periods(self, group_by: str) -> list:
        if group_by == "shift" and self.site_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Vardiya bazlı görünüm için bir fabrika seçin")
        return periods(self.start, self.end, group_by, self.tz, self.instances)

    def window_dict(self) -> dict:
        return {"from": iso(self.start), "to": iso(self.end), "label": self.window_label, "timezone": str(self.tz.key)}


def _ctx(conn: pymssql.Connection = Depends(get_db), scope: ScopeT = "plant", id: int | None = None,  # noqa: A002
         preset: str | None = None, from_: str | None = Query(default=None, alias="from"),
         to: str | None = None) -> Ctx:
    return Ctx(conn, scope, id, preset, from_, to)


def _csv(rows: list[dict], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    if rows:
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    # Excel'in Türkçe karakterleri doğru açması için UTF-8 BOM
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _flat(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update({f"{k}_{kk}": vv for kk, vv in v.items()})
        elif not isinstance(v, list):
            out[k] = v
    return out


# --- OEE -------------------------------------------------------------------------

@router.get("/oee")
def oee(ctx: Ctx = Depends(_ctx), group_by: GroupBy = "none", breakdown: Literal["none", "machine", "line"] = "none",
        format: Literal["json", "csv"] = "json") -> object:  # noqa: A002
    """Kapsam için OEE özeti, isteğe bağlı dönem serisi ve makine/hat kırılımı.

    ``group_by=hour&breakdown=machine`` ısı haritası, ``breakdown=machine`` karşılaştırma grafiği içindir.
    """
    # Henüz başlamamış dönemler gösterilmez (gelecek boş sütun/nokta üretmesin)
    plist = [p for p in ctx.periods(group_by) if p.start < ctx.now] if group_by != "none" else []
    if len(plist) > MAX_PERIODS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"çok fazla dönem ({len(plist)}); daha büyük bir group_by seçin")

    data = load_machine_data(ctx.conn, ctx.machines, ctx.start, ctx.end)

    def calc(m: MachineInfo, start: datetime, end: datetime) -> OeeResult:
        plan = ctx.plan.for_line(m.line_id)
        return compute(data[m.id], (start, end), plan.shift_windows, plan.planned_stops, ctx.now)

    def total(results: list[OeeResult]) -> OeeResult:
        acc = OeeResult(machine_count=0)
        for r in results:
            acc = acc + r
        return acc

    per_machine = {m.id: calc(m, ctx.start, ctx.end) for m in ctx.machines}
    summary = total(list(per_machine.values()))

    series = []
    for p in plist:
        results = {m.id: calc(m, p.start, p.end) for m in ctx.machines}
        item = {"label": p.label, "from": iso(p.start), "to": iso(p.end), **total(list(results.values())).as_dict()}
        if breakdown == "machine":
            item["machines"] = [{"machine_id": m.id, "code": m.code, **_metrics(results[m.id])} for m in ctx.machines]
        elif breakdown == "line":
            item["lines"] = _by_line(ctx.machines, results)
        series.append(item)

    result: dict = {"window": ctx.window_dict(), "summary": summary.as_dict(), "series": series}
    if breakdown == "machine":
        result["machines"] = [
            {"machine_id": m.id, "code": m.code, "name": m.name, "line_id": m.line_id, "line_name": m.line_name,
             **per_machine[m.id].as_dict()} for m in ctx.machines
        ]
    elif breakdown == "line":
        result["lines"] = _by_line(ctx.machines, per_machine, full=True)

    if format == "csv":
        rows = [{"donem": s["label"], "baslangic": s["from"], "bitis": s["to"], **_flat({k: v for k, v in s.items() if k not in ("label", "from", "to", "machines", "lines")})}
                for s in series] or [{"donem": ctx.window_label, **_flat(result["summary"])}]
        return _csv(rows, "oee.csv")
    return result


def _metrics(r: OeeResult) -> dict:
    d = r.as_dict()
    return {k: d[k] for k in ("availability", "performance", "quality", "oee", "total_count", "planned_seconds", "run_seconds", "unattributed_count")}


def _by_line(machines: list[MachineInfo], results: dict[int, OeeResult], full: bool = False) -> list[dict]:
    groups: dict[int, list[MachineInfo]] = defaultdict(list)
    for m in machines:
        groups[m.line_id].append(m)
    out = []
    for line_id, ms in groups.items():
        acc = OeeResult(machine_count=0)
        for m in ms:
            acc = acc + results[m.id]
        out.append({"line_id": line_id, "line_name": ms[0].line_name, **(acc.as_dict() if full else _metrics(acc))})
    return out


# --- Duruş Pareto ------------------------------------------------------------------------

@router.get("/reports/downtime-pareto")
def downtime_pareto(ctx: Ctx = Depends(_ctx), planned_only: bool = Query(default=True, description="yalnızca planlı üretim süresi içindeki duruşlar"),
                    format: Literal["json", "csv"] = "json") -> object:  # noqa: A002
    """Duruş nedenlerine göre toplam süre ve adet (azalan sıralı, kümülatif yüzdeyle)."""
    ids = [m.id for m in ctx.machines]
    if not ids:
        return {"window": ctx.window_dict(), "total_seconds": 0, "reasons": [], "excluded_seconds": 0, "excluded_count": 0}
    rows = fetch_all(ctx.conn, f"""
        SELECT d.machine_id, d.start_ts, d.end_ts, d.reason_id, dr.code, dr.name, dr.category, dr.color
        FROM dbo.downtime_logs d LEFT JOIN dbo.downtime_reasons dr ON dr.id = d.reason_id
        WHERE d.machine_id IN ({", ".join(map(str, ids))}) AND d.start_ts < %(end)s AND (d.end_ts IS NULL OR d.end_ts > %(start)s)""",
        {"start": ctx.start, "end": ctx.end})

    window = [(ctx.start, min(ctx.end, ctx.now))]
    scope_by_machine = {m.id: iv.intersect(ctx.plan.for_line(m.line_id).shift_windows, window) if planned_only else window for m in ctx.machines}
    agg: dict = {}
    # Vardiya dışında kalan duruşlar sessizce kaybolmasın: kart altında not olarak gösterilir
    excluded_seconds, excluded_count = 0.0, 0
    for r in rows:
        own = [(r["start_ts"], r["end_ts"] or ctx.now)]
        seconds = iv.total_seconds(iv.intersect(own, scope_by_machine[r["machine_id"]]))
        outside = iv.total_seconds(iv.intersect(own, window)) - seconds
        excluded_seconds += outside
        if seconds <= 0:
            excluded_count += outside > 0
            continue
        key = r["reason_id"]
        item = agg.setdefault(key, {"reason_id": key, "code": r["code"], "name": r["name"] or "Nedeni atanmamış",
                                    "category": r["category"] or "unassigned", "color": r["color"], "seconds": 0.0, "count": 0})
        item["seconds"] += seconds
        item["count"] += 1

    reasons = sorted(agg.values(), key=lambda x: x["seconds"], reverse=True)
    total_seconds = sum(r["seconds"] for r in reasons)
    cumulative = 0.0
    for r in reasons:
        cumulative += r["seconds"]
        r["seconds"] = round(r["seconds"])
        r["share"] = round(r["seconds"] / total_seconds, 4) if total_seconds else 0
        r["cumulative_share"] = round(cumulative / total_seconds, 4) if total_seconds else 0

    if format == "csv":
        return _csv(reasons, "durus-pareto.csv")
    return {"window": ctx.window_dict(), "total_seconds": round(total_seconds), "reasons": reasons,
            "excluded_seconds": round(excluded_seconds), "excluded_count": excluded_count}


# --- Durum zaman çizelgesi -----------------------------------------------------------------

@router.get("/reports/state-timeline")
def state_timeline(ctx: Ctx = Depends(_ctx)) -> dict:
    """Makine başına durum aralıkları (gantt) ve duruş kayıtları; pencereye kırpılmış."""
    ids = [m.id for m in ctx.machines]
    if len(ids) > 50:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "zaman çizelgesi en fazla 50 makine için istenebilir")
    if not ids:
        return {"window": ctx.window_dict(), "machines": [], "shifts": []}
    in_ids = ", ".join(map(str, ids))
    rng = {"start": ctx.start, "end": ctx.end}
    states = fetch_all(ctx.conn, f"""
        SELECT machine_id, state, start_ts, end_ts FROM dbo.machine_state_intervals
        WHERE machine_id IN ({in_ids}) AND start_ts < %(end)s AND (end_ts IS NULL OR end_ts > %(start)s) ORDER BY machine_id, start_ts""", rng)
    downs = fetch_all(ctx.conn, f"""
        SELECT d.id, d.machine_id, d.start_ts, d.end_ts, d.reason_id, dr.name AS reason, dr.category, dr.color, d.note
        FROM dbo.downtime_logs d LEFT JOIN dbo.downtime_reasons dr ON dr.id = d.reason_id
        WHERE d.machine_id IN ({in_ids}) AND d.start_ts < %(end)s AND (d.end_ts IS NULL OR d.end_ts > %(start)s) ORDER BY d.start_ts""", rng)

    end_cap = min(ctx.end, ctx.now)

    def clip(s, e):
        return iso(max(s, ctx.start)), iso(min(e or ctx.now, end_cap))

    out = []
    for m in ctx.machines:
        segs = []
        for s in (x for x in states if x["machine_id"] == m.id):
            a, b = clip(s["start_ts"], s["end_ts"])
            if a < b:
                segs.append({"state": s["state"], "from": a, "to": b, "open": s["end_ts"] is None})
        dts = [{"id": d["id"], "from": clip(d["start_ts"], d["end_ts"])[0], "to": clip(d["start_ts"], d["end_ts"])[1],
                "open": d["end_ts"] is None, "reason_id": d["reason_id"], "reason": d["reason"], "category": d["category"] or "unassigned",
                "color": d["color"], "note": d["note"]}
               for d in downs if d["machine_id"] == m.id]
        plan = ctx.plan.for_line(m.line_id)
        out.append({"machine_id": m.id, "code": m.code, "name": m.name, "segments": segs, "downtimes": dts,
                    # Makinenin planlı (vardiyası olan) zamanı ve yalnızca kendi vardiyalarının molaları
                    "plan": [{"from": iso(a), "to": iso(b)} for a, b in iv.intersect(plan.shift_windows, [(ctx.start, ctx.end)])],
                    "breaks": [{"name": n, "from": iso(a), "to": iso(b)} for i in plan.instances for n, a, b in i.named_stops]})
    shifts = [{"label": i.label, "from": iso(max(i.start, ctx.start)), "to": iso(min(i.end, ctx.end)),
               "planned_stops": [{"name": n, "from": iso(a), "to": iso(b)} for n, a, b in i.named_stops]} for i in ctx.instances]
    return {"window": ctx.window_dict(), "machines": out, "shifts": shifts}


# --- Üretim --------------------------------------------------------------------------------

@router.get("/reports/production")
def production(ctx: Ctx = Depends(_ctx), group_by: GroupBy = "hour", format: Literal["json", "csv"] = "json") -> object:  # noqa: A002
    """Dönem başına toplam/hurda/iyi adet (planlı süre filtresi olmadan, tüm üretim)."""
    plist = [p for p in ctx.periods(group_by) if p.start < ctx.now]
    if len(plist) > MAX_PERIODS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "çok fazla dönem; daha büyük bir group_by seçin")
    data = load_machine_data(ctx.conn, ctx.machines, ctx.start, ctx.end)
    rows = []
    for p in plist:
        total = scrap = gap = 0
        for m in ctx.machines:
            d = data[m.id]
            # Veri kesintisi sonrası (zamanı bilinmeyen) üretim de sayılır: bağlantının geldiği dakikanın döneminde
            gap += sum(c for _, c in d.events_in("gap_total", p.start, p.end))
            total += sum(c for _, c in d.events_in("total", p.start, p.end))
            scrap += sum(q for _, q in d.events_in("scrap" if d.scrap_source == "plc" else "manual", p.start, p.end))
            if d.scrap_source == "plc":
                scrap += sum(q for _, q in d.events_in("gap_scrap", p.start, p.end))
        total += gap
        scrap = min(scrap, total)
        rows.append({"label": p.label, "from": iso(p.start), "to": iso(p.end), "total_count": total, "scrap_count": scrap,
                     "good_count": total - scrap, "gap_count": gap})
    if format == "csv":
        return _csv(rows, "uretim.csv")
    return {"window": ctx.window_dict(), "series": rows,
            "totals": {k: sum(r[k] for r in rows) for k in ("total_count", "scrap_count", "good_count", "gap_count")}}


# --- Telemetri -------------------------------------------------------------------------------

@router.get("/telemetry")
def telemetry(machine_id: int, tags: str = Query(description="virgülle ayrılmış tag adları"),
              from_: str | None = Query(default=None, alias="from"), to: str | None = None, preset: str | None = None,
              max_points: int = Query(default=2000, ge=10, le=5000), conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Ham telemetri; uzun aralıklarda zaman kovalarına özetlenir (avg/min/max)."""
    tz = plant_timezone(conn)
    start, end, label = resolve_window(preset, from_, to, tz, load_shifts(conn, scope_site(conn, "machine", machine_id)))
    names = [t.strip() for t in tags.split(",") if t.strip()][:20]
    if not names:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "en az bir tag adı verin")
    span = (end - start).total_seconds()
    bucket = max(1, int(span // max_points) + (1 if span % max_points else 0))
    placeholders = ", ".join(["%s"] * len(names))
    rows = fetch_all(conn, f"""
        SELECT tag_name,
               DATEADD(second, (DATEDIFF_BIG(second, %s, ts) / %s) * %s, %s) AS bucket_ts,
               AVG(value) AS avg, MIN(value) AS min, MAX(value) AS max, COUNT(*) AS n
        FROM dbo.machine_telemetry
        WHERE machine_id = %s AND tag_name IN ({placeholders}) AND ts >= %s AND ts < %s
        GROUP BY tag_name, DATEADD(second, (DATEDIFF_BIG(second, %s, ts) / %s) * %s, %s)
        ORDER BY tag_name, bucket_ts""",
        (start, bucket, bucket, start, machine_id, *names, start, end, start, bucket, bucket, start))
    series: dict[str, list] = {n: [] for n in names}
    for r in rows:
        series[r["tag_name"]].append({"ts": iso(r["bucket_ts"]), "avg": r["avg"], "min": r["min"], "max": r["max"], "n": r["n"]})
    return {"window": {"from": iso(start), "to": iso(end), "label": label}, "bucket_seconds": bucket, "series": series}


# --- İstasyonlar (darboğaz analizi) ---------------------------------------------------------

@router.get("/reports/stations")
def stations(machine_id: int, from_: str | None = Query(default=None, alias="from"), to: str | None = None,
             preset: str | None = None, max_buckets: int = Query(default=96, ge=10, le=500),
             conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Seri istasyonlu makinede istasyon başına çalışma oranı, parça başına çevrim süresi ve zaman kovaları.

    Telemetri her okuma döngüsünde (değişmese de) yazıldığından, koşu bitinin 1 olduğu örneklerin
    oranı istasyonun çalıştığı sürenin oranıdır. En yüksek oranlı istasyon darboğaz adayıdır:
    seri hatta en yavaş istasyon en uzun çalışır, diğerleri onu bekler.

    İstasyon çevrimi = koşu bitinin 1 olduğu toplam süre ÷ dönemde çıkan parça (tamponsuz seri hatta her parça her
    istasyondan bir kez geçer). Darbe saymak yerine parçaya bölünür: darboğazda bit parçalar arasında hiç düşmeyebilir,
    kısa düşüşler de örneklemede kaçar; ikisinde de darbeler birleşip çevrimi şişirirdi.
    """
    row = fetch_one(conn, """
        SELECT m.id, c.tags_json, c.poll_ms FROM dbo.machines m
        LEFT JOIN dbo.machine_plc_configs c ON c.machine_id = m.id WHERE m.id = %s""", (machine_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Makine bulunamadı")
    tags = [TagDefinition(**t) for t in json.loads(row["tags_json"] or "[]")]
    station_tags = sorted((t.station, t.name) for t in tags if t.station is not None and t.station_signal == "running")

    tz = plant_timezone(conn)
    now = utcnow()
    start, end, label = resolve_window(preset, from_, to, tz, load_shifts(conn, scope_site(conn, "machine", machine_id)), now)
    end = max(start, min(end, now))   # gelecek boş kova üretmesin
    window = {"from": iso(start), "to": iso(end), "label": label}
    span = max(1, int((end - start).total_seconds()))
    bucket = max(1, -(-span // max_buckets))
    if not station_tags:
        return {"window": window, "bucket_seconds": bucket, "stations": [], "bottleneck_station": None, "parts": 0}

    names = [n for _, n in station_tags]
    placeholders = ", ".join(["%s"] * len(names))
    # Tek taramada kova başına örnek sayıları ve koşu süresi. Koşu süresi: 1 olan her örnek bir sonraki örneğe kadar
    # sürer; okuma döngüsünden çok uzun boşluklar (edge/bağlantı kesintisi) bilinmeyen durumdur, sayılmaz.
    gap_ms = max(5 * (row["poll_ms"] or 1000), 5000)
    rows = fetch_all(conn, f"""
        SELECT tag_name,
               DATEADD(second, (DATEDIFF_BIG(second, %s, ts) / %s) * %s, %s) AS bucket_ts,
               SUM(CASE WHEN value <> 0 THEN 1 ELSE 0 END) AS run_n, COUNT(*) AS n,
               SUM(CASE WHEN value <> 0 AND dur <= %s THEN dur ELSE 0 END) AS run_ms
        FROM (
            SELECT tag_name, ts, value, DATEDIFF_BIG(millisecond, ts, LEAD(ts) OVER (PARTITION BY tag_name ORDER BY ts)) AS dur
            FROM dbo.machine_telemetry
            WHERE machine_id = %s AND tag_name IN ({placeholders}) AND ts >= %s AND ts < %s
        ) x
        GROUP BY tag_name, DATEADD(second, (DATEDIFF_BIG(second, %s, ts) / %s) * %s, %s)
        ORDER BY tag_name, bucket_ts""",
        (start, bucket, bucket, start, gap_ms, machine_id, *names, start, end, start, bucket, bucket, start))
    by_tag: dict[str, list[dict]] = defaultdict(list)
    run_ms: dict[str, int] = defaultdict(int)
    for r in rows:
        by_tag[r["tag_name"]].append(r)
        run_ms[r["tag_name"]] += r["run_ms"] or 0
    parts = int(fetch_one(conn, """
        SELECT COALESCE(SUM(delta), 0) AS n FROM dbo.counter_deltas_1m
        WHERE machine_id = %s AND role = 'total_count' AND bucket_ts >= %s AND bucket_ts < %s""",
        (machine_id, start, end))["n"])

    out = []
    for station, name in station_tags:
        buckets = by_tag.get(name, [])
        run_n = sum(b["run_n"] for b in buckets)
        n = sum(b["n"] for b in buckets)
        run_seconds = (run_ms.get(name) or 0) / 1000
        out.append({
            "station": station,
            "tag": name,
            "run_ratio": run_n / n if n else None,
            "samples": n,
            "run_seconds": run_seconds,
            # Çok az parçada (ör. vardiya yeni başladı) dönem kenarındaki yarım parçalar sonucu bozar
            "cycle_seconds": run_seconds / parts if parts >= STATION_MIN_PARTS and run_seconds > 0 else None,
            "buckets": [{"ts": iso(b["bucket_ts"]), "run_ratio": b["run_n"] / b["n"], "samples": b["n"]} for b in buckets],
        })
    # Tek istasyonda ya da hiç çalışma yokken "darboğaz" anlamsız
    measured = [s for s in out if s["run_ratio"]]
    bottleneck = max(measured, key=lambda s: s["run_ratio"])["station"] if len(measured) >= 2 else None
    return {"window": window, "bucket_seconds": bucket, "stations": out, "bottleneck_station": bottleneck, "parts": parts}


# --- Canlı vardiya özeti (operatör ekranı / canlı panel) --------------------------------------

@router.get("/oee/live")
def live(conn: pymssql.Connection = Depends(get_db), scope: ScopeT = "plant", id: int | None = None,  # noqa: A002
         machines: str | None = Query(default=None, description="virgülle ayrılmış makine id'leri: yalnızca bunlar toplanır")) -> dict:
    """Mevcut vardiya için makine başına OEE özeti. Aktif vardiya yoksa bugünün verisi döner.

    Kapsam birden çok fabrikayı içeriyorsa her fabrika kendi vardiyasıyla hesaplanır (``sites``); üst düzey
    ``window`` ilk fabrikanınkidir, ``summary`` hepsinin toplamıdır. ``machines`` verilirse (canlı panelde kullanıcının
    seçtiği birimler) her fabrikada yalnızca o makineler toplanır ve seçili makinesi olmayan fabrikalar ``sites``'ta yer almaz.
    """
    only = _parse_ids(machines)
    names = {r["id"]: r["name"] for r in fetch_all(conn, "SELECT id, name FROM dbo.sites ORDER BY sort_order, id")}
    parts = ([_live_part(conn, "site", sid, only) for sid in names] if scope == "plant" and len(names) > 1
             else [_live_part(conn, scope, id, only)])
    if only is not None:
        # Pencere bilgisi için en az bir parça kalır (seçimde hiç makine yoksa özet boş döner)
        parts = [p for p in parts if p[2]] or parts[:1]
    acc = OeeResult(machine_count=0)
    for _, result, _ in parts:
        acc = acc + result
    machines = [m for _, _, ms in parts for m in ms]
    sites = [{"site_id": ctx.site_id, "site_name": names.get(ctx.site_id), "window": ctx.window_dict(),
              "summary": {**_metrics(result), "on_plan": any(m["on_plan"] for m in ms)}} for ctx, result, ms in parts]
    return {"window": sites[0]["window"], "summary": {**_metrics(acc), "on_plan": any(m["on_plan"] for m in machines)},
            "machines": machines, "sites": sites}


def _parse_ids(raw: str | None) -> set[int] | None:
    """"1,2,3" → {1, 2, 3}; boş/verilmemiş → None (süzme yok)."""
    if raw is None or not raw.strip():
        return None
    try:
        ids = {int(x) for x in raw.split(",") if x.strip()}
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "machines virgülle ayrılmış sayılar olmalı") from None
    if len(ids) > 1000:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "en fazla 1000 makine seçilebilir")
    return ids


def _live_part(conn: pymssql.Connection, scope: str, scope_id: int | None,
               only: set[int] | None = None) -> tuple[Ctx, OeeResult, list[dict]]:
    """Tek fabrikalı kapsamın mevcut vardiyası: (bağlam, toplam, makine satırları). ``only`` verilirse yalnızca o makineler."""
    try:
        ctx = Ctx(conn, scope, scope_id, "current_shift", None, None)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        ctx = Ctx(conn, scope, scope_id, "today", None, None)
    if only is not None:
        ctx.machines = [m for m in ctx.machines if m.id in only]
    data = load_machine_data(ctx.conn, ctx.machines, ctx.start, ctx.end)
    machines = []
    acc = OeeResult(machine_count=0)
    for m in ctx.machines:
        plan = ctx.plan.for_line(m.line_id)
        r = compute(data[m.id], (ctx.start, ctx.end), plan.shift_windows, plan.planned_stops, ctx.now)
        acc = acc + r
        # on_plan: makine bu vardiyada (pencerede) üretim planlı mı — değilse arayüz "planlı üretim yok" der
        on_plan = bool(iv.intersect(plan.shift_windows, [(ctx.start, ctx.end)]))
        machines.append({"machine_id": m.id, "code": m.code, **_metrics(r), "scrap_count": r.scrap_count, "on_plan": on_plan})
    return ctx, acc, machines
