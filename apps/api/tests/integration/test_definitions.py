from conftest import default_site_id, make_site, unique


def test_product_and_rates(client, admin):
    p = client.post("/api/products", headers=admin, json={"code": unique("urun"), "name": "Ürün"}).json()
    machines = client.get("/api/machines", headers=admin).json()[:2]
    body = [{"machine_id": m["id"], "ideal_cycle_seconds": 12.5} for m in machines]
    r = client.put(f"/api/products/{p['id']}/rates", headers=admin, json=body)
    assert r.status_code == 200 and len(r.json()) == len(machines)
    assert float(r.json()[0]["ideal_cycle_seconds"]) == 12.5
    assert client.put(f"/api/products/{p['id']}/rates", headers=admin, json=body + body[:1]).status_code == 422
    assert client.put(f"/api/products/{p['id']}/rates", headers=admin, json=[{"machine_id": machines[0]["id"], "ideal_cycle_seconds": 0}]).status_code == 422


def test_night_shift_with_planned_stop(client, admin):
    r = client.post("/api/shifts", headers=admin, json={
        "site_id": default_site_id(client, admin), "name": unique("Gece"), "start_local": "22:00", "end_local": "06:00", "days_mask": 31,
        "planned_stops": [{"name": "Yemek", "start_local": "02:00", "duration_minutes": 30}],
    })
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["start_local"] == "22:00:00" and s["planned_stops"][0]["start_local"] == "02:00:00"


def test_planned_stop_outside_shift_rejected(client, admin):
    r = client.post("/api/shifts", headers=admin, json={
        "site_id": default_site_id(client, admin), "name": unique("Gündüz"), "start_local": "08:00", "end_local": "16:00",
        "planned_stops": [{"name": "Geç mola", "start_local": "15:45", "duration_minutes": 30}],
    })
    assert r.status_code == 422


def test_overlapping_planned_stops_rejected(client, admin):
    r = client.post("/api/shifts", headers=admin, json={
        "site_id": default_site_id(client, admin), "name": unique("V"), "start_local": "08:00", "end_local": "16:00",
        "planned_stops": [{"name": "Yemek", "start_local": "12:00", "duration_minutes": 30}, {"name": "Çay", "start_local": "12:10", "duration_minutes": 15}],
    })
    assert r.status_code == 422 and "çakışıyor" in r.text
    # Gece yarısını aşan vardiyada sıralama vardiya başlangıcına göre: 23:45 + 15 dk, 00:00 çayıyla çakışmaz
    r = client.post("/api/shifts", headers=admin, json={
        "site_id": default_site_id(client, admin), "name": unique("Gece"), "start_local": "22:00", "end_local": "06:00",
        "planned_stops": [{"name": "Çay", "start_local": "00:00", "duration_minutes": 15}, {"name": "Yemek", "start_local": "23:45", "duration_minutes": 15}],
    })
    assert r.status_code == 201, r.text


def test_replace_shift_history(client, admin):
    s = client.post("/api/shifts", headers=admin, json={"site_id": default_site_id(client, admin), "name": unique("V"),
                                                        "start_local": "08:00", "end_local": "16:00"}).json()
    assert s["valid_from"] is None and len(s["versions"]) == 1
    # valid_from null → bütün geçmiş yeni saatlerle değişir (tek sürüm kalır)
    r = client.put(f"/api/shifts/{s['id']}", headers=admin, json={
        "name": s["name"], "start_local": "07:00", "end_local": "15:00", "valid_from": None,
        "planned_stops": [{"name": "Çay", "start_local": "10:00", "duration_minutes": 15}],
    })
    assert r.json()["start_local"] == "07:00:00" and len(r.json()["planned_stops"]) == 1 and len(r.json()["versions"]) == 1
    assert client.put(f"/api/shifts/{s['id']}", headers=admin, json={"name": s["name"], "start_local": "07:00", "end_local": "15:00"}).status_code == 422


def test_shift_versions(client, admin):
    site = default_site_id(client, admin)
    s = client.post("/api/shifts", headers=admin, json={"site_id": site, "name": unique("V"), "start_local": "08:00", "end_local": "16:00"}).json()
    # Gelecekte geçerli sürüm: bugünkü saatler değişmez, sürüm listesine eklenir
    r = client.put(f"/api/shifts/{s['id']}", headers=admin, json={"name": "Yeni ad", "start_local": "07:00", "end_local": "15:00",
                                                                   "valid_from": "2099-01-01"}).json()
    assert (r["name"], r["start_local"], r["valid_from"]) == ("Yeni ad", "08:00:00", None)
    assert [v["valid_from"] for v in r["versions"]] == [None, "2099-01-01"]
    # Daha erken bir tarihten itibaren yeni saatler → sonraki sürümler silinir
    r = client.put(f"/api/shifts/{s['id']}", headers=admin, json={"name": "Yeni ad", "start_local": "06:00", "end_local": "14:00",
                                                                   "valid_from": "2098-06-01"}).json()
    assert [(v["valid_from"], v["start_local"]) for v in r["versions"]] == [(None, "08:00:00"), ("2098-06-01", "06:00:00")]
    # Sürüm geri alınabilir; tek sürüm silinemez
    later = r["versions"][1]["id"]
    assert len(client.delete(f"/api/shifts/{s['id']}/versions/{later}", headers=admin).json()["versions"]) == 1
    assert client.delete(f"/api/shifts/{s['id']}/versions/{r['versions'][0]['id']}", headers=admin).status_code == 409
    assert client.delete(f"/api/shifts/{s['id']}", headers=admin).status_code == 204


def test_work_patterns(client, admin, users):
    site = make_site(client, admin)
    day = client.post("/api/shifts", headers=admin, json={"site_id": site["id"], "name": "Gündüz", "start_local": "08:00", "end_local": "16:00"}).json()
    other_site_shift = client.get("/api/shifts", headers=admin, params={"site_id": default_site_id(client, admin)}).json()[0]
    assert client.post("/api/work-patterns", headers=admin, json={"site_id": site["id"], "name": "x", "shift_ids": [other_site_shift["id"]]}).status_code == 422
    assert client.post("/api/work-patterns", headers=users["operator"], json={"site_id": site["id"], "name": "x"}).status_code == 403
    p = client.post("/api/work-patterns", headers=admin, json={"site_id": site["id"], "name": "1 vardiya", "shift_ids": [day["id"], day["id"]]}).json()
    assert (p["shift_ids"], p["in_use"], p["locked"]) == ([day["id"]], False, False)
    empty = client.post("/api/work-patterns", headers=admin, json={"site_id": site["id"], "name": "Üretim yok"}).json()
    assert empty["shift_ids"] == []
    assert [x["name"] for x in client.get("/api/work-patterns", headers=users["viewer"], params={"site_id": site["id"]}).json()] == ["1 vardiya", "Üretim yok"]
    # Düzende kullanılan vardiya silinemez
    r = client.delete(f"/api/shifts/{day['id']}", headers=admin)
    assert r.status_code == 409 and "1 vardiya" in r.text
    assert client.patch(f"/api/work-patterns/{p['id']}", headers=admin, json={"shift_ids": []}).json()["shift_ids"] == []
    assert client.delete(f"/api/work-patterns/{empty['id']}", headers=admin).status_code == 204


def test_downtime_reasons(client, admin):
    parent = client.post("/api/downtime-reasons", headers=admin, json={"code": unique("ARIZA")[:32], "name": "Arıza", "category": "unplanned"}).json()
    child = client.post("/api/downtime-reasons", headers=admin, json={"code": unique("HID")[:32], "name": "Hidrolik", "category": "unplanned", "parent_id": parent["id"]})
    assert child.status_code == 201
    assert client.patch(f"/api/downtime-reasons/{parent['id']}", headers=admin, json={"parent_id": parent["id"]}).status_code == 422
    assert client.post("/api/downtime-reasons", headers=admin, json={"code": "X1", "name": "x", "category": "bilinmeyen"}).status_code == 422
    assert child.json()["color"] is None
    assert client.patch(f"/api/downtime-reasons/{parent['id']}", headers=admin, json={"color": "teal"}).json()["color"] == "teal"
    assert client.patch(f"/api/downtime-reasons/{parent['id']}", headers=admin, json={"color": None}).json()["color"] is None
    assert client.patch(f"/api/downtime-reasons/{parent['id']}", headers=admin, json={"color": "#ff0000"}).status_code == 422


def test_settings(client, admin):
    assert client.patch("/api/settings", headers=admin, json={"timezone": "Mars/Olympus"}).status_code == 422
    r = client.patch("/api/settings", headers=admin, json={"timezone": "Europe/Istanbul", "min_downtime_seconds": 90})
    assert r.status_code == 200 and r.json()["min_downtime_seconds"] == 90
    client.patch("/api/settings", headers=admin, json={"min_downtime_seconds": 60})


def test_database_uses_simple_recovery(db):
    # Gece tam yedek alınır; FULL modelde log yedeği olmadan log dosyası sınırsız büyür (db/migrate.py)
    with db.cursor() as cur:
        cur.execute("SELECT recovery_model_desc AS m FROM sys.databases WHERE name = DB_NAME()")
        assert cur.fetchone()["m"] == "SIMPLE"
