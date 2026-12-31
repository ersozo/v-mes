"""Enerji analizörü tanımları, son durum, akış planı ve saklama işi."""

import json

from conftest import default_edge_id, default_site_id, make_line_and_machine, make_site, unique
from mes_api.flows import service
from mes_api.flows.repository import load_meter_specs
from mes_api.jobs import run_job


def make(client, admin, **kw):
    body = {"code": unique("en"), "name": "Analizör", "site_id": default_site_id(client, admin), "edge_id": default_edge_id(client, admin),
            "host": unique("plc"), "db_number": 100, **kw}
    return client.post("/api/energy/meters", headers=admin, json=body)


def test_crud_and_roles(client, admin, users):
    r = make(client, admin)
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["machine_id"] is None and m["state"] == "no_data" and m["values"] is None and m["meter_index"] == 1
    url = f"/api/energy/meters/{m['id']}"
    assert client.get(url, headers=users["viewer"]).status_code == 200
    assert client.patch(url, headers=users["operator"], json={"name": "x"}).status_code == 403
    assert client.patch(url, headers=admin, json={"code": "yeni"}).status_code == 422
    assert client.patch(url, headers=admin, json={"name": "Yeni", "db_number": 200}).json()["db_number"] == 200
    assert make(client, admin, host="http://10.0.0.1").status_code == 422
    assert make(client, admin, host=m["host"], db_number=200).status_code == 409   # aynı kaynak
    assert client.delete(url, headers=admin).status_code == 204
    assert client.get(url, headers=admin).status_code == 404


def test_machine_link_and_site_rules(client, admin):
    machine = make_line_and_machine(client, admin)
    m = make(client, admin, site_id=None, machine_id=machine["id"]).json()
    assert m["machine_code"] == machine["code"] and m["site_id"] == default_site_id(client, admin)
    other = make_site(client, admin)["id"]
    assert make(client, admin, site_id=other, machine_id=machine["id"]).status_code == 422
    url = f"/api/energy/meters/{m['id']}"
    assert client.patch(url, headers=admin, json={"machine_id": None}).json()["machine_id"] is None
    # Makine silinince analizör kalır
    client.patch(url, headers=admin, json={"machine_id": machine["id"]})
    assert client.delete(f"/api/machines/{machine['id']}", headers=admin).status_code == 204
    assert client.get(url, headers=admin).json()["machine_id"] is None


def test_parent_rules(client, admin):
    a = make(client, admin).json()
    b = make(client, admin, parent_id=a["id"]).json()
    assert client.patch(f"/api/energy/meters/{a['id']}", headers=admin, json={"parent_id": b["id"]}).status_code == 422
    assert make(client, admin, site_id=make_site(client, admin)["id"], parent_id=a["id"]).status_code == 422
    assert client.delete(f"/api/energy/meters/{a['id']}", headers=admin).status_code == 409


def test_status_history_and_purge(client, admin, db):
    m = make(client, admin).json()
    url = f"/api/energy/meters/{m['id']}"
    with db.cursor() as cur:
        cur.execute("""INSERT INTO dbo.energy_meter_status (meter_id, plc_online, comm_ok, error_code, last_seen_ts, last_update_ts, values_json)
                       VALUES (%s, 1, 1, 0, SYSUTCDATETIME(), SYSUTCDATETIME(), %s)""", (m["id"], json.dumps({"p_total": 1500.5})))
        for days in (0, 400):
            cur.execute("INSERT INTO dbo.energy_samples_1m (meter_id, bucket_ts, samples, p_total) VALUES (%s, DATEADD(day, -%s, SYSUTCDATETIME()), 12, 1)", (m["id"], days))
    db.commit()
    got = client.get(url, headers=admin).json()
    assert got["state"] == "ok" and got["values"] == {"p_total": 1500.5}
    assert client.delete(url, headers=admin).status_code == 409
    assert run_job("energy_purge")["status"] == "success"
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM dbo.energy_samples_1m WHERE meter_id = %s", (m["id"],))
        assert cur.fetchone()["n"] == 1


def test_flow_plan_contains_meter(client, admin, db, monkeypatch):
    class NR:
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def get_flows(self): return [], "r0"

    monkeypatch.setattr(service, "_admin", lambda edge: NR())
    m = make(client, admin).json()
    p = next(p for p in service.plan(db) if p.edge.code == "edge-01")
    assert p.meter_count >= 1 and f"mes-energy-{m['site_id']}" in p.diff.added_tabs
    topic = f"{next(s['slug'] for s in client.get('/api/sites', headers=admin).json() if s['id'] == m['site_id'])}/_meter/{m['code']}/telemetry"
    assert topic in json.dumps(p.managed)
    client.patch(f"/api/energy/meters/{m['id']}", headers=admin, json={"is_active": False})
    db.commit()
    p = next(p for p in service.plan(db) if p.edge.code == "edge-01")
    assert f"/_meter/{m['code']}/" not in json.dumps(p.managed)


def test_history_and_consumption(client, admin, db):
    m = make(client, admin).json()
    with db.cursor() as cur:
        # Yerel gün sınırına takılmamak için son 24 saat; iki çeyrek normal, biri kesinti sonrası
        for minutes, kind, gap, delta in ((60, "e_active_import", 0, 2500), (75, "e_active_import", 0, 1000), (90, "e_active_import", 1, 40000),
                                          (60, "e_reactive_q1", 0, 500), (60, "production_count", 0, 7)):
            cur.execute("""INSERT INTO dbo.energy_deltas_15m (meter_id, bucket_ts, kind, is_gap, delta)
                           VALUES (%s, DATEADD(minute, -%s, SYSUTCDATETIME()), %s, %s, %s)""", (m["id"], minutes, kind, gap, delta))
        # Ağırlıklı ortalama: (10×100 + 30×200) / 40 = 175; ikinci dakikada gerilim ölçülmemiş
        cur.execute("""DECLARE @t datetime2(0) = DATEADD(minute, -120, SYSUTCDATETIME());
                       INSERT INTO dbo.energy_samples_1m (meter_id, bucket_ts, samples, p_total, p_total_max, u_l1n)
                       VALUES (%s, @t, 10, 100, 150, 230), (%s, DATEADD(minute, 1, @t), 30, 200, 900, NULL)""", (m["id"], m["id"]))
    db.commit()
    url = f"/api/energy/meters/{m['id']}/history?preset=last_24h"
    h = client.get(url, headers=admin).json()
    assert h["totals"]["kwh"] == 435 and h["totals"]["gap_kwh"] == 400 and h["totals"]["inductive_kvarh"] == 5
    assert h["totals"]["max_demand_kw"] == 100   # 25 kWh × 4; kesinti payı demand sayılmaz
    assert h["totals"]["production_count"] == 7
    assert sum(b["kwh"] for b in h["consumption"]) == 35 and h["consumption_unit"] == "hour"
    assert len(h["consumption"]) in (24, 25)   # verisi olmayan saatler de listede
    fine = client.get(url + "&max_points=2000", headers=admin).json()
    assert [s["p_total"] for s in fine["samples"]] == [100, 200]
    coarse = client.get(url + "&max_points=10", headers=admin).json()["samples"]
    if len(coarse) == 1:   # iki dakika aynı kovadaysa
        assert coarse[0]["p_total"] == 175 and coarse[0]["p_total_max"] == 900 and coarse[0]["u_l1n"] == 230
    c = client.get("/api/energy/consumption?preset=last_24h", headers=admin).json()
    assert next(x for x in c["meters"] if x["meter_id"] == m["id"]) == {"meter_id": m["id"], "kwh": 435, "gap_kwh": 400}
    assert client.get(f"/api/energy/meters/{m['id']}/history?preset=last_7_days", headers=admin).json()["consumption_unit"] == "day"
    assert client.get("/api/energy/meters/999999/history", headers=admin).status_code == 404


def test_report(client, admin, db, users):
    site = make_site(client, admin)["id"]
    main = make(client, admin, site_id=site, demand_limit_kw=90).json()
    sub = make(client, admin, site_id=site, parent_id=main["id"]).json()
    assert main["demand_limit_kw"] == 90
    # Bugün/dün sınırına takılmamak için özel aralık: 10–12 Mart 2026 (fabrika saati)
    with db.cursor() as cur:
        for m, ts, kind, gap, delta in (
            (main, "2026-03-10T06:00", "e_active_import", 0, 2500), (main, "2026-03-10T06:15", "e_active_import", 0, 1500),
            (main, "2026-03-11T06:00", "e_active_import", 1, 6000), (main, "2026-03-10T06:00", "e_reactive_q1", 0, 3000),
            (main, "2026-03-10T06:00", "e_reactive_q4", 0, 500), (sub, "2026-03-10T06:00", "e_active_import", 0, 1000),
            (main, "2026-03-08T06:00", "e_active_import", 0, 5000),
        ):
            cur.execute("INSERT INTO dbo.energy_deltas_15m (meter_id, bucket_ts, kind, is_gap, delta) VALUES (%s, %s, %s, %s, %s)", (m["id"], ts + ":00", kind, gap, delta))
    db.commit()
    base = f"/api/energy/report?site_id={site}&from=2026-03-09T21:00:00Z&to=2026-03-11T21:00:00Z"
    r = client.get(base + "&group_by=day", headers=users["viewer"]).json()
    s = r["summary"]
    # Alt sayaç toplama girmez; kesinti payı tüketime girer, demand'e girmez
    assert s["kwh"] == 100 and s["gap_kwh"] == 60 and s["prev_kwh"] == 50
    assert s["prev_complete"] is False   # ilk ölçüm önceki dönemin ortasında
    assert s["max_demand_kw"] == 100 and s["max_demand_ts"] == "2026-03-10T06:00:00Z" and s["demand_limit_kw"] == 90
    assert s["inductive_ratio"] == 0.3 and s["capacitive_ratio"] == 0.05 and r["limits"] == {"inductive": 0.2, "capacitive": 0.15}
    assert [(x["label"], x["kwh"], x["prev_kwh"]) for x in r["series"]] == [("2026-03-10", 40, 50), ("2026-03-11", 60, None)]
    assert r["heatmap"][0]["hours"][9] == 40 and r["heatmap"][1]["hours"][9] is None
    assert [(m["id"], m["in_total"], m["kwh"]) for m in sorted(r["meters"], key=lambda m: m["id"])] == [(main["id"], True, 100), (sub["id"], False, 10)]
    only = client.get(base + f"&group_by=quarter&meter_id={sub['id']}", headers=admin).json()
    assert only["summary"]["kwh"] == 10 and only["summary"]["demand_limit_kw"] is None and len(only["series"]) == 192
    csv = client.get(base + "&group_by=day&format=csv", headers=admin)
    assert csv.headers["content-type"].startswith("text/csv") and "2026-03-10;40,000" in csv.text
    assert main["code"] in client.get(base + "&format=csv&part=meters", headers=admin).text
    assert client.get(base + "&meter_id=999999", headers=admin).status_code == 404
    assert client.get(f"/api/energy/report?site_id={site}&preset=this_year&group_by=quarter", headers=admin).status_code == 422
    assert client.get("/api/energy/report?preset=this_year&group_by=month", headers=admin).status_code == 200
    assert client.patch(f"/api/energy/meters/{main['id']}", headers=admin, json={"demand_limit_kw": None}).json()["demand_limit_kw"] is None


def test_reactive_limits_are_settings(client, admin):
    r = client.patch("/api/settings", headers=admin, json={"energy_inductive_limit_pct": 33, "energy_capacitive_limit_pct": 20})
    assert r.status_code == 200
    assert client.get("/api/energy/report?preset=today", headers=admin).json()["limits"] == {"inductive": 0.33, "capacitive": 0.2}
    assert client.patch("/api/settings", headers=admin, json={"energy_inductive_limit_pct": 0}).status_code == 422
    client.patch("/api/settings", headers=admin, json={"energy_inductive_limit_pct": 20, "energy_capacitive_limit_pct": 15})


def test_energy_suite_layout(client, admin, db):
    base = {"layout": "energy_suite", "db_number": 120, "db_offset": 2408}
    assert make(client, admin, **base).status_code == 422   # birimler zorunlu
    units = {"energy_unit": "Wh", "power_unit": "W"}
    r = make(client, admin, **base, **units, status_ok=0, energy_address="db120,lr2538")
    assert r.status_code == 201, r.text
    m = r.json()
    assert (m["db_offset"], m["status_ok"], m["energy_address"]) == (2408, 0, "DB120,LREAL2538")
    # Aynı DB'de başka ofset ayrı analizördür; aynı ofset değildir
    assert make(client, admin, host=m["host"], **{**base, "db_offset": 3000}, **units).status_code == 201
    assert make(client, admin, host=m["host"], **base, **units).status_code == 409
    for bad in ({"db_offset": 2409}, {"db_offset": 65500}, {"energy_address": "DB120,REAL4"}, {"energy_address": "x"}):
        assert make(client, admin, **{**base, **units, **bad}).status_code == 422, bad
    url = f"/api/energy/meters/{m['id']}"
    assert client.patch(url, headers=admin, json={"energy_unit": None}).status_code == 422
    p = client.patch(url, headers=admin, json={"db_number": 5000, "status_ok": None, "energy_address": None}).json()
    assert (p["db_number"], p["db_offset"], p["status_ok"], p["energy_address"]) == (5000, 2408, None, None)
    db.commit()
    spec = next(s for s in load_meter_specs(db) if s.code == m["code"])
    assert dict((t.name, t.address) for t in spec.tags)["e_active_import"] == "DB5000,LREAL2520"
    # Ölçümler 0 ve status hata bildirmiyorsa analizör kapalıdır; status hata bildiriyorsa okunamıyordur
    with db.cursor() as cur:
        cur.execute("INSERT INTO dbo.energy_meter_status (meter_id, plc_online, comm_ok, error_code, last_seen_ts) VALUES (%s, 1, 0, 0, SYSUTCDATETIME())", (m["id"],))
        db.commit()
        assert client.get(url, headers=admin).json()["state"] == "off"
        for code, state in ((0xFFFF, "off"), (0x8003, "comm_error")):
            cur.execute("UPDATE dbo.energy_meter_status SET error_code = %s WHERE meter_id = %s", (code, m["id"]))
            db.commit()
            assert client.get(url, headers=admin).json()["state"] == state
    # V-MES düzenine dönünce Energy Suite alanları temizlenir
    v = client.patch(url, headers=admin, json={"layout": "vmes", "db_offset": 0}).json()
    assert v["layout"] == "vmes" and v["energy_unit"] is None and v["power_unit"] is None
