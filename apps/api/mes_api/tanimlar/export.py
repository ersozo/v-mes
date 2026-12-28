"""Veritabanındaki tanımları dosya modeline çevirir. Çıktı deterministiktir (aynı veri → aynı JSON, exported_at hariç)."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime

import pymssql

from mes_api.db import fetch_all, fetch_one
from mes_api.tanimlar.model import MakineDosyasi, MachineDoc, SettingsDoc, TanimDosyasi


def _group(rows: list[dict], key: str) -> dict[object, list[dict]]:
    out: dict[object, list[dict]] = defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return out


def _settings(conn: pymssql.Connection) -> dict:
    rows = {r["key"]: r["value"] for r in fetch_all(conn, "SELECT [key], value FROM dbo.plant_settings")}
    return {k: rows[k] for k in SettingsDoc.model_fields if k in rows}


def _machines(conn: pymssql.Connection, machine_id: int | None = None) -> list[dict]:
    """Makine blokları (PLC + arıza kodları); line_id ile birlikte."""
    where = " WHERE m.id = %s" if machine_id is not None else ""
    params = (machine_id,) if machine_id is not None else None
    machines = fetch_all(conn, f"""
        SELECT m.id, m.line_id, m.code, m.name, m.is_active, m.state_source, m.counter_idle_seconds, m.scrap_source, m.sort_order,
               c.machine_id AS has_plc, e.code AS edge, c.protocol, c.host, c.port, c.rack, c.slot, c.poll_ms, c.tags_json
        FROM dbo.machines m
        LEFT JOIN dbo.machine_plc_configs c ON c.machine_id = m.id
        LEFT JOIN dbo.edges e ON e.id = c.edge_id{where}
        ORDER BY m.sort_order, m.code""", params)
    faults = _group(fetch_all(conn, f"""
        SELECT f.machine_id, f.code, f.plc_text, f.plc_group, f.bit_address, r.code AS reason, f.counts_as_stop
        FROM dbo.machine_fault_codes f LEFT JOIN dbo.downtime_reasons r ON r.id = f.reason_id
        {"WHERE f.machine_id = %s" if machine_id is not None else ""} ORDER BY f.code""", params), "machine_id")
    out = []
    for m in machines:
        plc = None
        if m["has_plc"] is not None:
            plc = {k: m[k] for k in ("edge", "protocol", "host", "port", "rack", "slot", "poll_ms")}
            plc["tags"] = json.loads(m["tags_json"])
        out.append({
            "line_id": m["line_id"],
            **{k: m[k] for k in ("code", "name", "is_active", "state_source", "counter_idle_seconds", "scrap_source", "sort_order")},
            "plc": plc,
            "fault_codes": [{k: f[k] for k in ("code", "plc_text", "plc_group", "bit_address", "reason", "counts_as_stop")} for f in faults[m["id"]]],
        })
    return out


def export_definitions(conn: pymssql.Connection, now: datetime | None = None) -> TanimDosyasi:
    sites = fetch_all(conn, "SELECT id, slug, name, sort_order FROM dbo.sites ORDER BY sort_order, slug")
    areas = _group(fetch_all(conn, "SELECT id, site_id, slug, name, sort_order FROM dbo.areas ORDER BY sort_order, slug"), "site_id")
    lines = _group(fetch_all(conn, "SELECT id, area_id, slug, name, sort_order, is_standalone FROM dbo.lines ORDER BY sort_order, slug"), "area_id")
    machines = _group(_machines(conn), "line_id")
    plans = _group(fetch_all(conn, """SELECT lp.line_id, p.name AS pattern, lp.start_date, lp.end_date
                                      FROM dbo.line_plans lp JOIN dbo.work_patterns p ON p.id = lp.pattern_id
                                      ORDER BY lp.start_date"""), "line_id")
    shifts = _group(fetch_all(conn, "SELECT id, site_id, name FROM dbo.shifts ORDER BY name"), "site_id")
    versions = _group(fetch_all(conn, """SELECT id, shift_id, valid_from, start_local, end_local, days_mask FROM dbo.shift_versions
                                         ORDER BY ISNULL(valid_from, '0001-01-01')"""), "shift_id")
    stops = _group(fetch_all(conn, """SELECT shift_version_id, name, start_local, duration_minutes FROM dbo.planned_stop_definitions
                                      ORDER BY start_local, name"""), "shift_version_id")
    patterns = _group(fetch_all(conn, "SELECT id, site_id, name, sort_order FROM dbo.work_patterns ORDER BY sort_order, name"), "site_id")
    pattern_shifts = _group(fetch_all(conn, """SELECT ps.pattern_id, s.name FROM dbo.work_pattern_shifts ps JOIN dbo.shifts s ON s.id = ps.shift_id
                                               ORDER BY s.name"""), "pattern_id")
    rates = _group(fetch_all(conn, """SELECT r.product_id, m.code AS machine, r.ideal_cycle_seconds FROM dbo.product_machine_rates r
                                      JOIN dbo.machines m ON m.id = r.machine_id ORDER BY m.code"""), "product_id")

    doc = {
        "exported_at": now or datetime.now(UTC),
        "settings": _settings(conn),
        "edges": [
            {k: v for k, v in e.items() if not (k == "nodered_url" and e["kind"] == "local")}
            for e in fetch_all(conn, "SELECT code, name, kind, nodered_url, is_active, notes FROM dbo.edges ORDER BY code")
        ],
        "downtime_reasons": fetch_all(conn, """
            SELECT r.code, r.name, r.category, p.code AS parent, r.color, r.is_active, r.sort_order
            FROM dbo.downtime_reasons r LEFT JOIN dbo.downtime_reasons p ON p.id = r.parent_id ORDER BY r.sort_order, r.code"""),
        "sites": [{
            "slug": s["slug"], "name": s["name"], "sort_order": s["sort_order"],
            "shifts": [{
                "name": sh["name"],
                "versions": [{
                    **{k: v[k] for k in ("valid_from", "start_local", "end_local", "days_mask")},
                    "planned_stops": [{k: st[k] for k in ("name", "start_local", "duration_minutes")} for st in stops[v["id"]]],
                } for v in versions[sh["id"]]],
            } for sh in shifts[s["id"]]],
            "work_patterns": [{
                "name": p["name"], "sort_order": p["sort_order"], "shifts": [x["name"] for x in pattern_shifts[p["id"]]],
            } for p in patterns[s["id"]]],
            "areas": [{
                "slug": a["slug"], "name": a["name"], "sort_order": a["sort_order"],
                "lines": [{
                    **{k: l[k] for k in ("slug", "name", "sort_order", "is_standalone")},
                    "plans": [{k: p[k] for k in ("pattern", "start_date", "end_date")} for p in plans[l["id"]]],
                    "machines": [{k: v for k, v in m.items() if k != "line_id"} for m in machines[l["id"]]],
                } for l in lines[a["id"]]],
            } for a in areas[s["id"]]],
        } for s in sites],
        "products": [{
            **{k: p[k] for k in ("code", "name", "is_active")},
            "rates": [{k: r[k] for k in ("machine", "ideal_cycle_seconds")} for r in rates[p["id"]]],
        } for p in fetch_all(conn, "SELECT id, code, name, is_active FROM dbo.products ORDER BY code")],
    }
    return TanimDosyasi.model_validate(doc)


def export_machine(conn: pymssql.Connection, machine_id: int, now: datetime | None = None) -> MakineDosyasi | None:
    rows = _machines(conn, machine_id)
    if not rows:
        return None
    machine = {k: v for k, v in rows[0].items() if k != "line_id"}
    return MakineDosyasi(exported_at=now or datetime.now(UTC), machine=MachineDoc.model_validate(machine))


def dump(doc: TanimDosyasi | MakineDosyasi) -> str:
    """Okunabilir JSON: varsayılan değerler de yazılır (dosya kendini anlatsın); edge_id / reason_id yazılmaz."""
    data = doc.model_dump(mode="json", exclude=_internal_fields(doc))
    for e in data.get("edges", []):
        if e["kind"] == "local":
            e.pop("nodered_url")   # içe aktarılan kurulumun kendi Node-RED adresi kullanılır
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _internal_fields(doc: TanimDosyasi | MakineDosyasi) -> dict:
    machine_ex = {"plc": {"edge_id"}, "fault_codes": {"__all__": {"reason_id"}}}
    if isinstance(doc, MakineDosyasi):
        return {"machine": machine_ex}
    return {"sites": {"__all__": {"areas": {"__all__": {"lines": {"__all__": {"machines": {"__all__": machine_ex}}}}}}}}


def has_definitions(conn: pymssql.Connection) -> dict[str, int]:
    """İçe aktarmayı engelleyen mevcut kayıtlar (boş kurulumda hepsi 0)."""
    row = fetch_one(conn, """
        SELECT (SELECT COUNT(*) FROM dbo.areas) AS areas, (SELECT COUNT(*) FROM dbo.edges) AS edges,
               (SELECT COUNT(*) FROM dbo.shifts) AS shifts, (SELECT COUNT(*) FROM dbo.work_patterns) AS work_patterns,
               (SELECT COUNT(*) FROM dbo.products) AS products, (SELECT COUNT(*) FROM dbo.downtime_reasons) AS downtime_reasons,
               (SELECT COUNT(*) FROM dbo.machines) AS machines, (SELECT COUNT(*) FROM dbo.utility_prices) AS utility_prices""")
    assert row is not None
    return {k: int(v) for k, v in row.items() if v}
