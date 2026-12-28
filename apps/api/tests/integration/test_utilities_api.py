"""Birim fiyat kalemleri, aylık fiyatlar ve enerji raporundaki maliyet."""

import pytest

from conftest import make_line_and_machine, make_site, unique
from test_energy_api import make


def electricity(client, admin):
    return next(u for u in client.get("/api/utilities", headers=admin).json() if u["code"] == "electricity")["id"]


def test_utilities_crud(client, admin):
    names = [u["name"] for u in client.get("/api/utilities", headers=admin).json()]
    assert names[:3] == ["Elektrik", "Su", "Doğalgaz"]
    site, name = make_site(client, admin)["id"], unique("Atık su")
    u = client.post("/api/utilities", headers=admin, json={"name": name, "unit": "m³"}).json()
    url = f"/api/utilities/{u['id']}"
    assert client.post("/api/utilities", headers=admin, json={"name": name, "unit": "m³"}).status_code == 409
    assert client.patch(url, headers=admin, json={"unit": "ton"}).status_code == 204
    assert client.put(f"/api/utility-prices/2026-05?site_id={site}", headers=admin, json={"prices": [{"utility_id": u["id"], "unit_price": 12.5}]}).status_code == 204
    # Fiyat girildikten sonra birim değişemez ve kalem silinemez
    assert client.patch(url, headers=admin, json={"unit": "m³"}).status_code == 409 and client.delete(url, headers=admin).status_code == 409
    assert client.put(f"/api/utility-prices/2026-05?site_id={site}", headers=admin, json={"prices": [{"utility_id": u["id"]}]}).status_code == 204
    assert client.delete(url, headers=admin).status_code == 204
    e = electricity(client, admin)
    assert client.delete(f"/api/utilities/{e}", headers=admin).status_code == 409
    assert client.patch(f"/api/utilities/{e}", headers=admin, json={"unit": "MWh"}).status_code == 409


def test_prices_save_replace_and_validate(client, admin):
    site, e = make_site(client, admin)["id"], electricity(client, admin)
    url = f"/api/utility-prices/2026-03?site_id={site}"
    listing = f"/api/utility-prices?year=2026&site_id={site}"
    assert client.put(url, headers=admin, json={"prices": [{"utility_id": e, "invoice_amount": 1234.56, "invoice_quantity": 400, "note": " Mart "}]}).status_code == 204
    assert client.get(listing, headers=admin).json() == [
        {"utility_id": e, "month": "2026-03", "note": "Mart", "unit_price": 3.0864, "invoice_quantity": 400.0, "invoice_amount": 1234.56}]
    assert client.put(url, headers=admin, json={"prices": [{"utility_id": e, "unit_price": 3.493698}]}).status_code == 204
    saved = client.get(listing, headers=admin).json()
    assert len(saved) == 1 and saved[0]["unit_price"] == 3.493698 and saved[0]["invoice_amount"] is None
    assert client.get(f"/api/utility-prices?year=2025&site_id={site}", headers=admin).json() == []
    assert client.put(url, headers=admin, json={"prices": [{"utility_id": e, "invoice_amount": 5}]}).status_code == 422
    assert client.put(url, headers=admin, json={"prices": [{"utility_id": 999999, "unit_price": 1}]}).status_code == 422
    assert client.put(f"/api/utility-prices/2026-13?site_id={site}", headers=admin, json={"prices": []}).status_code == 422
    assert client.put("/api/utility-prices/2026-03?site_id=999999", headers=admin, json={"prices": []}).status_code == 404


@pytest.mark.parametrize("role,expected", [("engineer", 204), ("operator", 403), ("viewer", 403)])
def test_roles(client, admin, users, role, expected):
    site = make_site(client, admin)["id"]
    assert client.put(f"/api/utility-prices/2026-03?site_id={site}", headers=users[role], json={"prices": []}).status_code == expected
    assert client.get(f"/api/utility-prices?year=2026&site_id={site}", headers=users[role]).status_code == 200


def test_report_cost_and_energy_per_piece(client, admin, db):
    machine = make_line_and_machine(client, admin)
    meter = make(client, admin, site_id=None, machine_id=machine["id"]).json()
    site, e = meter["site_id"], electricity(client, admin)
    report = f"/api/energy/report?site_id={site}&meter_id={meter['id']}&from=2024-01-31T21:00:00Z&to=2024-03-31T21:00:00Z&group_by=month"
    with db.cursor() as cur:
        for ts, delta, gap in (("2024-02-10T06:00:00", 1000, 0), ("2024-03-10T06:00:00", 2000, 0), ("2024-03-11T06:00:00", 1000, 1)):
            cur.execute("INSERT INTO dbo.energy_deltas_15m (meter_id, bucket_ts, kind, is_gap, delta) VALUES (%s, %s, 'e_active_import', %s, %s)", (meter["id"], ts, gap, delta))
        # İlk ölçümden önceki üretim (500) sayılmaz
        for ts, role, n in (("2024-02-05T06:00:00", "total_count", 500), ("2024-02-10T07:00:00", "total_count", 70), ("2024-03-10T07:00:00", "total_gap", 10), ("2024-03-10T07:00:00", "scrap_count", 3)):
            cur.execute("INSERT INTO dbo.counter_deltas_1m (machine_id, bucket_ts, role, delta) VALUES (%s, %s, %s, %s)", (machine["id"], ts, role, n))
    db.commit()
    r = client.get(report, headers=admin).json()
    assert r["summary"]["cost"] is None and r["summary"]["unpriced_kwh"] == 40
    client.put(f"/api/utility-prices/2024-02?site_id={site}", headers=admin, json={"prices": [{"utility_id": e, "unit_price": 2}]})
    r = client.get(report, headers=admin).json()
    # Mart faturası girilmemiş: Şubat fiyatıyla tahmini
    assert r["summary"]["cost"] == 80 and r["prices"][1] == {"month": "2024-03", "unit_price": 2.0, "source_month": "2024-02"}
    client.put(f"/api/utility-prices/2024-03?site_id={site}", headers=admin, json={"prices": [{"utility_id": e, "unit_price": 3}]})
    r = client.get(report, headers=admin).json()
    assert [(s["cost"], s["gap_cost"]) for s in r["series"]] == [(20, None), (90, 30)] and r["summary"]["cost"] == 110
    m = next(x for x in r["meters"] if x["id"] == meter["id"])
    assert m["cost"] == 110 and m["production_count"] == 80 and m["kwh_per_piece"] == 0.5
    # Makineye üretim verisi analizörden sonra gelmeye başladıysa önceki enerji de sayılmaz
    with db.cursor() as cur:
        cur.execute("DELETE FROM dbo.counter_deltas_1m WHERE machine_id = %s AND bucket_ts < '2024-03-01'", (machine["id"],))
    db.commit()
    m = next(x for x in client.get(report, headers=admin).json()["meters"] if x["id"] == meter["id"])
    assert m["kwh"] == 40 and m["production_count"] == 10 and m["kwh_per_piece"] == 1   # 07:00 öncesindeki 20 kWh dışarıda
    csv = client.get(report + "&format=csv", headers=admin).text
    assert "maliyet_tl" in csv and "90,000" in csv
    client.put(f"/api/utility-prices/2024-02?site_id={site}", headers=admin, json={"prices": [{"utility_id": e}]})
    client.put(f"/api/utility-prices/2024-03?site_id={site}", headers=admin, json={"prices": [{"utility_id": e}]})
