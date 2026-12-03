"""OEE uçtan uca: birim testindeki elle hesaplanmış senaryo gerçek veritabanı üzerinden."""

from datetime import datetime

import pytest

from conftest import make_line_and_machine, make_site, unique

DAY = 12  # 2026-10-12 Pazartesi; yerel 08:00–16:00 = UTC 05:00–13:00


def utc(h, m=0):
    return datetime(2026, 10, DAY, h, m)


@pytest.fixture
def isolated_shift(client, admin):
    """Kendi fabrikasında tek vardiya: başka testlerin vardiyaları senaryoyu etkilemez."""
    site = make_site(client, admin)
    s = client.post("/api/shifts", headers=admin, json={"site_id": site["id"], "name": "Gündüz", "start_local": "08:00", "end_local": "16:00",
                                                        "planned_stops": [{"name": "Yemek", "start_local": "12:00", "duration_minutes": 30}]}).json()
    client.patch("/api/settings", headers=admin, json={"timezone": "Europe/Istanbul"})
    return s


@pytest.fixture
def scenario(client, admin, db, isolated_shift):
    m = make_line_and_machine(client, admin, site_id=isolated_shift["site_id"], scrap_source="plc")
    p = client.post("/api/products", headers=admin, json={"code": unique("p"), "name": "Ürün"}).json()
    client.put(f"/api/products/{p['id']}/rates", headers=admin, json=[{"machine_id": m["id"], "ideal_cycle_seconds": 30}])
    reasons = {r["code"]: r["id"] for r in client.get("/api/downtime-reasons", headers=admin).json()}
    mid = m["id"]
    with db.cursor() as cur:
        cur.execute("INSERT INTO dbo.machine_state_intervals (machine_id, state, start_ts, end_ts) VALUES (%s, 'running', %s, %s)", (mid, utc(5), utc(13)))
        for start, end, code in [(utc(6), utc(6, 30), "ARIZA-MEK"), (utc(7), utc(7, 20), None),
                                 (utc(8), utc(8, 10), "URUN-DEG"), (utc(10), utc(10, 30), "BAKIM-PLN")]:
            cur.execute("INSERT INTO dbo.downtime_logs (machine_id, start_ts, end_ts, reason_id) VALUES (%s, %s, %s, %s)",
                        (mid, start, end, reasons.get(code) if code else None))
        cur.execute("""INSERT INTO dbo.counter_deltas_1m (machine_id, bucket_ts, role, delta) VALUES
                       (%s, %s, 'total_count', 600), (%s, %s, 'total_count', 50), (%s, %s, 'scrap_count', 30)""",
                    (mid, utc(5, 30), mid, utc(9, 10), mid, utc(5, 31)))
        cur.execute("INSERT INTO dbo.production_orders (order_no, product_id, machine_id, target_qty, status) OUTPUT inserted.id VALUES (%s, %s, %s, 1000, 'done')",
                    (unique("IE"), p["id"], mid))
        oid = cur.fetchone()["id"]
        cur.execute("INSERT INTO dbo.production_order_runs (production_order_id, machine_id, start_ts, end_ts) VALUES (%s, %s, %s, %s)", (oid, mid, utc(5), utc(13)))
        for i in range(120):
            cur.execute("INSERT INTO dbo.machine_telemetry (machine_id, tag_name, ts, value) VALUES (%s, 'temp', DATEADD(second, %s, %s), %s)",
                        (mid, i * 30, utc(5), 40 + (i % 10)))
    db.commit()
    return m


WINDOW = "from=2026-10-11T21:00:00Z&to=2026-10-12T21:00:00Z"


def test_oee_matches_hand_calculation(client, users, scenario):
    r = client.get(f"/api/oee?scope=machine&id={scenario['id']}&{WINDOW}", headers=users["viewer"])
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert s["planned_seconds"] == 420 * 60 and s["run_seconds"] == 360 * 60
    assert s["availability"] == pytest.approx(360 / 420, abs=1e-4)
    assert s["performance"] == pytest.approx(300 / 360, abs=1e-4)
    assert s["quality"] == pytest.approx(0.95, abs=1e-4)
    assert s["oee"] == pytest.approx((360 / 420) * (300 / 360) * 0.95, abs=1e-4)
    assert (s["total_count"], s["off_plan_count"], s["scrap_count"]) == (600, 50, 30)
    assert s["losses"] == {"availability_seconds": 3600, "unattributed_seconds": 0, "performance_seconds": 3600, "quality_seconds": 900, "fully_productive_seconds": 17100}


def test_line_scope_and_hourly_series(client, users, scenario):
    r = client.get(f"/api/oee?scope=line&id={scenario['line_id']}&{WINDOW}&group_by=hour&breakdown=machine", headers=users["viewer"]).json()
    assert r["summary"]["machine_count"] == 1
    assert len(r["series"]) == 24 and r["series"][8]["label"] == "2026-10-12 08:00"
    assert sum(p["total_count"] for p in r["series"]) == 600
    assert r["series"][8]["machines"][0]["code"] == scenario["code"]
    shift = client.get(f"/api/oee?scope=area&id={scenario['area_id']}&{WINDOW}&group_by=shift", headers=users["viewer"]).json()
    assert len(shift["series"]) == 1 and shift["series"][0]["oee"] == r["summary"]["oee"]


def test_downtime_pareto(client, users, scenario):
    r = client.get(f"/api/reports/downtime-pareto?scope=machine&id={scenario['id']}&{WINDOW}", headers=users["viewer"]).json()
    by_cat = {x["category"]: x["seconds"] for x in r["reasons"]}
    assert by_cat == {"unplanned": 1800, "planned": 1800, "unassigned": 1200, "changeover": 600}
    assert r["total_seconds"] == 5400 and r["reasons"][-1]["cumulative_share"] == 1.0
    assert any(x["name"] == "Nedeni atanmamış" for x in r["reasons"])
    assert (r["excluded_count"], r["excluded_seconds"]) == (0, 0)


def test_line_plan(client, admin, users, scenario, isolated_shift):
    mid, line_id, site_id = scenario["id"], scenario["line_id"], isolated_shift["site_id"]
    q = f"scope=machine&id={mid}&{WINDOW}"
    before = client.get(f"/api/oee?{q}", headers=users["viewer"]).json()["summary"]
    assert before["planned_seconds"] == 420 * 60

    evening = client.post("/api/shifts", headers=admin, json={"site_id": site_id, "name": "Akşam", "start_local": "20:00", "end_local": "21:00"}).json()
    only_evening = client.post("/api/work-patterns", headers=admin, json={"site_id": site_id, "name": "Akşam", "shift_ids": [evening["id"]]}).json()
    day = client.post("/api/work-patterns", headers=admin, json={"site_id": site_id, "name": "Gündüz", "shift_ids": [isolated_shift["id"]]}).json()
    foreign = client.post("/api/work-patterns", headers=admin, json={"site_id": make_site(client, admin)["id"], "name": "Yabancı"}).json()

    def apply(pattern_id, start="2026-10-12", end="2026-10-12", headers=admin):
        return client.post("/api/line-plans/apply", headers=headers,
                           json={"line_ids": [line_id], "pattern_id": pattern_id, "start_date": start, "end_date": end})

    assert apply(only_evening["id"], headers=users["operator"]).status_code == 403
    assert apply(foreign["id"]).status_code == 422
    assert apply(only_evening["id"], end="2026-10-11").status_code == 422

    # O gün yalnızca akşam vardiyası planlı → gündüzdeki her şey plan dışı (akşamın verisi yok → planlı süreye girmez)
    r = apply(only_evening["id"])
    assert r.status_code == 200 and [(x["start_date"], x["end_date"], x["created_by"]) for x in r.json()] == [("2026-10-12", "2026-10-12", "admin")]
    s = client.get(f"/api/oee?{q}", headers=users["viewer"]).json()["summary"]
    assert (s["planned_seconds"], s["no_data_seconds"], s["unplanned_downtime_seconds"]) == (0, 3600, 0)
    p = client.get(f"/api/reports/downtime-pareto?{q}", headers=users["viewer"]).json()
    assert p["total_seconds"] == 0 and p["excluded_count"] == 4
    t = client.get(f"/api/reports/state-timeline?{q}", headers=users["viewer"]).json()["machines"][0]
    assert t["plan"] == [{"from": "2026-10-12T17:00:00Z", "to": "2026-10-12T18:00:00Z"}] and t["breaks"] == []
    dts = client.get(f"/api/downtimes?machine_id={mid}", headers=users["viewer"]).json()
    assert len(dts) == 4 and all(d["off_plan"] for d in dts)

    # Gündüz düzeni → plansız günle aynı sonuç (akşam vardiyası artık plan dışı)
    apply(day["id"], end=None)
    assert client.get(f"/api/oee?{q}", headers=users["viewer"]).json()["summary"] == before
    t = client.get(f"/api/reports/state-timeline?{q}", headers=users["viewer"]).json()["machines"][0]
    assert t["plan"] == [{"from": "2026-10-12T05:00:00Z", "to": "2026-10-12T13:00:00Z"}]
    assert t["breaks"] == [{"name": "Yemek", "from": "2026-10-12T09:00:00Z", "to": "2026-10-12T09:30:00Z"}]
    assert not any(d["off_plan"] for d in client.get(f"/api/downtimes?machine_id={mid}", headers=users["viewer"]).json())
    plans = client.get("/api/line-plans", headers=users["viewer"], params={"line_id": line_id}).json()
    assert [(x["start_date"], x["end_date"]) for x in plans] == [("2026-10-12", None)]

    # Başlamış planda kullanılan düzenin vardiyaları değişemez, düzen silinemez
    assert client.patch(f"/api/work-patterns/{day['id']}", headers=admin, json={"shift_ids": [evening["id"]]}).status_code == 409
    assert client.patch(f"/api/work-patterns/{day['id']}", headers=admin, json={"name": "Gündüz (1V)"}).status_code == 200
    assert client.delete(f"/api/work-patterns/{day['id']}", headers=admin).status_code == 409

    # Vardiya saati o günden itibaren değişirse plan yeni saatleri kullanır; sürüm geri alınınca eski saatler döner
    v = client.put(f"/api/shifts/{isolated_shift['id']}", headers=admin, json={"name": "Gündüz", "start_local": "09:00", "end_local": "17:00",
                                                                                 "valid_from": "2026-10-12"}).json()
    t = client.get(f"/api/reports/state-timeline?{q}", headers=users["viewer"]).json()["machines"][0]
    assert t["plan"] == [{"from": "2026-10-12T06:00:00Z", "to": "2026-10-12T14:00:00Z"}] and t["breaks"] == []
    client.delete(f"/api/shifts/{isolated_shift['id']}/versions/{v['versions'][-1]['id']}", headers=admin)
    assert client.get(f"/api/oee?{q}", headers=users["viewer"]).json()["summary"] == before

    # Plan kaldırılınca bütün vardiyalara döner (gündüz + akşam)
    assert apply(None, end=None).json() == []
    s = client.get(f"/api/oee?{q}", headers=users["viewer"]).json()["summary"]
    assert (s["planned_seconds"], s["no_data_seconds"]) == (420 * 60, 3600)


def test_gap_production_counts_in_totals_not_in_oee(client, users, scenario, db):
    q = f"scope=machine&id={scenario['id']}&{WINDOW}"
    before = client.get(f"/api/oee?{q}", headers=users["viewer"]).json()["summary"]
    with db.cursor() as cur:   # bağlantı kesintisinden sonra 840 adet tek dakikada geldi (ingestion "total_gap" yazar)
        cur.execute("INSERT INTO dbo.counter_deltas_1m (machine_id, bucket_ts, role, delta) VALUES (%s, %s, 'total_gap', 840)", (scenario["id"], utc(9, 40)))
        cur.execute("SELECT production_order_id AS id FROM dbo.production_order_runs WHERE machine_id = %s", (scenario["id"],))
        oid = cur.fetchone()["id"]
    db.commit()
    s = client.get(f"/api/oee?{q}", headers=users["viewer"]).json()["summary"]
    assert (s["oee"], s["performance"], s["total_count"]) == (before["oee"], before["performance"], before["total_count"])
    assert s["gap_count"] == 840 and any("840 adet" in w for w in s["warnings"])
    p = client.get(f"/api/reports/production?{q}&group_by=day", headers=users["viewer"]).json()
    assert p["totals"]["total_count"] == 650 + 840 and p["totals"]["gap_count"] == 840
    # İş emri 05:00–13:00 çalıştı: yemek molasındaki 50 adet de ilerlemeye girer
    assert client.get(f"/api/production-orders/{oid}", headers=users["viewer"]).json()["produced_qty"] == 650 + 840


def test_downtime_pareto_reports_out_of_shift(client, users, scenario, db):
    with db.cursor() as cur:   # vardiya 05:00–13:00 UTC; 13:50–14:00 tamamen, 12:50–13:10 yarısı dışarıda
        cur.execute("INSERT INTO dbo.downtime_logs (machine_id, start_ts, end_ts) VALUES (%s, %s, %s), (%s, %s, %s)",
                    (scenario["id"], utc(13, 50), utc(14), scenario["id"], utc(12, 50), utc(13, 10)))
    db.commit()
    r = client.get(f"/api/reports/downtime-pareto?scope=machine&id={scenario['id']}&{WINDOW}", headers=users["viewer"]).json()
    assert r["total_seconds"] == 5400 + 600
    assert (r["excluded_count"], r["excluded_seconds"]) == (1, 600 + 600)


def test_state_timeline_production_and_telemetry(client, users, scenario):
    t = client.get(f"/api/reports/state-timeline?scope=machine&id={scenario['id']}&{WINDOW}", headers=users["viewer"]).json()
    assert t["machines"][0]["segments"] == [{"state": "running", "from": "2026-10-12T05:00:00Z", "to": "2026-10-12T13:00:00Z", "open": False}]
    assert len(t["machines"][0]["downtimes"]) == 4 and len(t["shifts"]) == 1
    assert all({"note", "color"} <= d.keys() for d in t["machines"][0]["downtimes"])
    assert t["shifts"][0]["planned_stops"] == [{"name": "Yemek", "from": "2026-10-12T09:00:00Z", "to": "2026-10-12T09:30:00Z"}]

    p = client.get(f"/api/reports/production?scope=machine&id={scenario['id']}&{WINDOW}&group_by=day", headers=users["viewer"]).json()
    assert p["totals"] == {"total_count": 650, "scrap_count": 30, "good_count": 620, "gap_count": 0}   # planlı süre filtresi yok

    tel = client.get(f"/api/telemetry?machine_id={scenario['id']}&tags=temp&from=2026-10-12T05:00:00Z&to=2026-10-12T06:00:00Z&max_points=12",
                     headers=users["viewer"]).json()
    assert tel["bucket_seconds"] == 300 and len(tel["series"]["temp"]) == 12
    assert sum(x["n"] for x in tel["series"]["temp"]) == 120


def test_csv_export(client, users, scenario):
    r = client.get(f"/api/reports/downtime-pareto?scope=machine&id={scenario['id']}&{WINDOW}&format=csv", headers=users["viewer"])
    assert r.headers["content-type"].startswith("text/csv")
    assert r.text.startswith("﻿reason_id;code;name") and "Nedeni atanmamış" in r.text
    o = client.get(f"/api/oee?scope=machine&id={scenario['id']}&{WINDOW}&group_by=hour&format=csv", headers=users["viewer"])
    assert o.text.count("\n") == 25


def test_window_validation_and_presets(client, admin, users, isolated_shift):
    assert client.get("/api/oee?from=2026-10-12T00:00:00Z", headers=users["viewer"]).status_code == 422
    assert client.get("/api/oee?from=2026-10-12T00:00:00Z&to=2026-10-11T00:00:00Z", headers=users["viewer"]).status_code == 422
    assert client.get("/api/oee?preset=today&group_by=hour", headers=users["viewer"]).status_code == 200
    assert client.get("/api/oee?preset=bogus", headers=users["viewer"]).status_code == 422
    assert client.get("/api/oee?scope=machine&preset=today", headers=users["viewer"]).status_code == 422
    assert client.get("/api/oee/live", headers=users["viewer"]).status_code == 200
    # Birden çok fabrika varken vardiya bazlı görünüm fabrika ister; canlı özet fabrika başına hesaplanır
    make_site(client, admin)
    assert client.get("/api/oee?preset=current_shift", headers=users["viewer"]).status_code == 422
    assert client.get("/api/oee?preset=today&group_by=shift", headers=users["viewer"]).status_code == 422
    assert client.get(f"/api/oee?scope=site&id={isolated_shift['site_id']}&preset=today&group_by=shift", headers=users["viewer"]).status_code == 200
    live = client.get("/api/oee/live", headers=users["viewer"]).json()
    sites = client.get("/api/sites", headers=users["viewer"]).json()
    assert [x["site_id"] for x in live["sites"]] == [x["id"] for x in sites] and live["window"] == live["sites"][0]["window"]


def test_stations_run_ratio_and_bottleneck(client, admin, users, db):
    tags = [{"name": "total_count", "address": "DB200,WORD956", "role": "total_count"},
            {"name": "ist1_kosu", "address": "DB200,X892.2", "role": "process", "station": 1, "station_signal": "running"},
            {"name": "ist2_kosu", "address": "DB200,X902.2", "role": "process", "station": 2, "station_signal": "running"},
            {"name": "ist3_kosu", "address": "DB200,X912.2", "role": "running", "station": 3, "station_signal": "running"},
            {"name": "temp", "address": "DB200,REAL0", "role": "process"}]
    m = make_line_and_machine(client, admin, state_source="tag",
                              plc={"host": "10.0.0.5", "port": 102, "rack": 0, "slot": 1, "poll_ms": 1000, "tags": tags})
    saved = client.get(f"/api/machines/{m['id']}", headers=admin).json()["plc"]["tags"]
    assert {t["name"]: t.get("station") for t in saved}["ist3_kosu"] == 3

    # 05:00–06:00 arası 60 örnek (dakikada bir): 1. istasyon %50, 2. istasyon %90, 3. istasyon %25 çalışıyor
    with db.cursor() as cur:
        for i in range(60):
            for tag, on in (("ist1_kosu", i % 2 == 0), ("ist2_kosu", i % 10 != 0), ("ist3_kosu", i % 4 == 0)):
                cur.execute("INSERT INTO dbo.machine_telemetry (machine_id, tag_name, ts, value) VALUES (%s, %s, DATEADD(second, %s, %s), %s)",
                            (m["id"], tag, i * 60, utc(5), 1.0 if on else 0.0))
    db.commit()

    r = client.get(f"/api/reports/stations?machine_id={m['id']}&from=2026-10-12T05:00:00Z&to=2026-10-12T06:00:00Z&max_buckets=12",
                   headers=users["viewer"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["bucket_seconds"] == 300 and body["bottleneck_station"] == 2
    st = {s["station"]: s for s in body["stations"]}
    assert [s["station"] for s in body["stations"]] == [1, 2, 3]
    assert st[1]["run_ratio"] == pytest.approx(0.5) and st[2]["run_ratio"] == pytest.approx(0.9) and st[3]["run_ratio"] == pytest.approx(0.25)
    assert len(st[1]["buckets"]) == 12 and sum(b["samples"] for b in st[1]["buckets"]) == 60

    # İstasyonu olmayan makine: boş liste; olmayan makine: 404
    plain = make_line_and_machine(client, admin)
    assert client.get(f"/api/reports/stations?machine_id={plain['id']}&preset=today", headers=users["viewer"]).json()["stations"] == []
    assert client.get("/api/reports/stations?machine_id=999999&preset=today", headers=users["viewer"]).status_code == 404


def test_station_cycle_seconds(client, admin, users, db):
    """İstasyon çevrimi = koşu süresi ÷ parça; biti hiç düşmeyen darboğazda da doğru, kesinti sayılmaz."""
    tags = [{"name": "total_count", "address": "DB200,WORD956", "role": "total_count"},
            {"name": "ist1_kosu", "address": "DB200,X892.2", "role": "process", "station": 1, "station_signal": "running"},
            {"name": "ist2_kosu", "address": "DB200,X902.2", "role": "process", "station": 2, "station_signal": "running"},
            {"name": "ist3_kosu", "address": "DB200,X912.2", "role": "process", "station": 3, "station_signal": "running"}]
    m = make_line_and_machine(client, admin, plc={"host": "10.0.0.5", "port": 102, "rack": 0, "slot": 1, "poll_ms": 1000, "tags": tags})
    # 05:00–05:10, saniyede bir örnek, 30 sn'de bir parça (20 parça):
    # 1. istasyon her parçanın ilk 18 sn'si, 2. istasyon hiç durmadan (darboğaz, bit düşmez), 3. istasyon ilk 6 sn'si.
    # 3. istasyonun 300–359. saniyeleri kayıp (edge kesintisi): o aralıktaki 12 sn koşu bilinmez, sayılmaz.
    rows = []
    for i in range(600):
        k = i % 30
        rows += [(m["id"], "ist1_kosu", i, 1.0 if k < 18 else 0.0), (m["id"], "ist2_kosu", i, 1.0)]
        if not 300 <= i < 360:
            rows.append((m["id"], "ist3_kosu", i, 1.0 if k < 6 else 0.0))
    with db.cursor() as cur:
        cur.executemany("INSERT INTO dbo.machine_telemetry (machine_id, tag_name, ts, value) VALUES (%s, %s, DATEADD(second, %s, '2026-10-12T05:00:00'), %s)", rows)
        cur.executemany("INSERT INTO dbo.counter_deltas_1m (machine_id, bucket_ts, role, delta) VALUES (%s, DATEADD(minute, %s, '2026-10-12T05:00:00'), 'total_count', 2)",
                        [(m["id"], i) for i in range(10)])
    db.commit()

    body = client.get(f"/api/reports/stations?machine_id={m['id']}&from=2026-10-12T05:00:00Z&to=2026-10-12T05:10:00Z",
                      headers=users["viewer"]).json()
    st = {s["station"]: s for s in body["stations"]}
    assert body["parts"] == 20 and body["bottleneck_station"] == 2
    assert st[1]["run_seconds"] == pytest.approx(360) and st[1]["cycle_seconds"] == pytest.approx(18)
    # Son örneğin süresi bilinmez (sonraki örnek yok): 599 sn
    assert st[2]["cycle_seconds"] == pytest.approx(29.95)
    assert st[3]["run_seconds"] == pytest.approx(108) and st[3]["cycle_seconds"] == pytest.approx(5.4)

    # Çok az parça: çevrim hesaplanmaz
    short = client.get(f"/api/reports/stations?machine_id={m['id']}&from=2026-10-12T05:00:00Z&to=2026-10-12T05:01:00Z",
                       headers=users["viewer"]).json()
    assert short["parts"] == 2 and all(s["cycle_seconds"] is None for s in short["stations"])


def test_live_machine_filter(client, admin, users, isolated_shift):
    """Canlı panelde seçilen birimler: özet yalnızca seçili makinelerden, seçimi olmayan fabrika listede yok."""
    v = users["viewer"]
    a = make_line_and_machine(client, admin, site_id=isolated_shift["site_id"])
    b = make_line_and_machine(client, admin, site_id=isolated_shift["site_id"])
    other = make_line_and_machine(client, admin, site_id=make_site(client, admin)["id"])

    live = client.get(f"/api/oee/live?machines={a['id']},{b['id']}", headers=v).json()
    assert {m["machine_id"] for m in live["machines"]} == {a["id"], b["id"]}
    assert [x["site_id"] for x in live["sites"]] == [isolated_shift["site_id"]]
    assert live["window"] == live["sites"][0]["window"]

    # Tek makine seçimi, o makinenin kendi kapsamıyla aynı özeti verir
    one = client.get(f"/api/oee/live?machines={other['id']}", headers=v).json()
    alone = client.get(f"/api/oee/live?scope=machine&id={other['id']}", headers=v).json()
    assert one["summary"] == alone["summary"] and [m["machine_id"] for m in one["machines"]] == [other["id"]]

    # Bilinmeyen id'ler yok sayılır: boş özet, ama pencere bilgisi döner
    none = client.get("/api/oee/live?machines=999999999", headers=v).json()
    assert none["machines"] == [] and none["summary"]["total_count"] == 0 and len(none["sites"]) == 1

    # Parametresiz davranış değişmez; bozuk liste reddedilir
    assert len(client.get("/api/oee/live", headers=v).json()["machines"]) >= 3
    assert client.get("/api/oee/live?machines=1,x", headers=v).status_code == 422
    assert client.get("/api/oee/live?machines=", headers=v).status_code == 200
