"""Tanım dosyası (ARCHITECTURE §7.3): dışa aktarma, doğrulama, boş kuruluma içe aktarma, makine dosyası."""

from __future__ import annotations

import copy
import json
import os
from dataclasses import replace

import pytest

from conftest import make_line_and_machine, unique
from mes_api.db import connect
from mes_api.settings import DbSettings
from mes_api.tanimlar.export import dump, export_definitions, has_definitions
from mes_api.tanimlar.importer import apply, check, import_definitions, parse

EMPTY_DB = os.environ.get("EMPTY_DB")   # make test-api-int: migration'ı uygulanmış, verisiz ikinci veritabanı


def _export(client, headers) -> dict:
    r = client.get("/api/admin/tanimlar/export", headers=headers)
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].startswith('attachment; filename="vmes-tanimlar-')
    return r.json()


def _without_time(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k != "exported_at"}


def _minimal() -> dict:
    """Küçük ama her bölümü olan geçerli bir dosya."""
    return {
        "format": "vmes-tanimlar", "version": 1,
        "settings": {"timezone": "Europe/Istanbul", "min_downtime_seconds": 90, "raw_retention_days": 180,
                     "edge_heartbeat_timeout_seconds": 30, "maintenance_hour_local": 3},
        "edges": [{"code": "hubbox-a", "name": "HUBBOX A", "kind": "hubbox", "nodered_url": "https://10.0.0.9:1880"},
                  {"code": "sunucu", "name": "Sunucu", "kind": "local"}],
        "downtime_reasons": [{"code": "ARIZA", "name": "Arıza", "category": "unplanned"},
                             {"code": "ARIZA-HID", "name": "Hidrolik", "category": "unplanned", "parent": "ARIZA", "color": "teal"}],
        "sites": [{
            "slug": "buzdolabi", "name": "Buzdolabı",
            "shifts": [{"name": "V1", "versions": [
                {"start_local": "08:00:00", "end_local": "16:00:00", "days_mask": 63,
                 "planned_stops": [{"name": "Yemek", "start_local": "12:00:00", "duration_minutes": 30}]},
                {"valid_from": "2026-12-01", "start_local": "07:30:00", "end_local": "15:30:00"}]},
                {"name": "V3", "versions": [{"start_local": "00:00:00", "end_local": "08:00:00"}]}],
            "work_patterns": [{"name": "1+3", "shifts": ["V1", "V3"]}, {"name": "Üretim yok", "sort_order": 9}],
            "areas": [{"slug": "mekanik-2", "name": "B2 Mekanik", "lines": [{
                "slug": "kapi", "name": "Kapı", "is_standalone": True,
                "plans": [{"pattern": "1+3", "start_date": "2026-11-19", "end_date": "2026-12-31"},
                          {"pattern": "Üretim yok", "start_date": "2027-01-01"}],
                "machines": [{
                    "code": "kp-01", "name": "Kapı panel 1", "state_source": "counter",
                    "plc": {"edge": "hubbox-a", "host": "192.168.10.1", "tags": [
                        {"name": "total_count", "address": "DB200,DINT0", "role": "total_count"},
                        {"name": "general", "address": "DB10,WORD0.2", "role": "alarm_bits"}]},
                    "fault_codes": [{"code": 1, "plc_text": "Acil stop", "bit_address": "DB10,X0.0", "reason": "ARIZA-HID"},
                                    {"code": 2, "plc_text": "Uyarı", "counts_as_stop": False}],
                }],
            }]}],
        }],
        "products": [{"code": "kapi-saci", "name": "Kapı sacı", "rates": [{"machine": "kp-01", "ideal_cycle_seconds": 19.5}]}],
    }


@pytest.fixture
def empty_db():
    if not EMPTY_DB:
        pytest.skip("EMPTY_DB tanımlı değil (make test-api-int)")
    with connect(replace(DbSettings.from_env(), database=EMPTY_DB)) as conn:
        assert has_definitions(conn) == {}, "EMPTY_DB boş olmalı (testler yazdıklarını geri alır)"
        yield conn
        conn.rollback()


def test_export_rbac_and_machine_file(client, admin, users):
    m = make_line_and_machine(client, admin, plc={"host": "10.0.0.5", "tags": [{"name": "total_count", "address": "DB1,DINT0", "role": "total_count"}]})
    doc = _export(client, admin)
    assert doc["format"] == "vmes-tanimlar" and doc["version"] == 1
    codes = [mm["code"] for s in doc["sites"] for a in s["areas"] for l in a["lines"] for mm in l["machines"]]
    assert m["code"] in codes
    # Dosyada veritabanı kimliği yok
    assert "edge_id" not in json.dumps(doc) and "reason_id" not in json.dumps(doc)
    assert client.get("/api/admin/tanimlar/export", headers=users["engineer"]).status_code == 403

    r = client.get(f"/api/machines/{m['id']}/tanim", headers=users["engineer"])
    assert r.status_code == 200, r.text
    mf = r.json()
    assert mf["format"] == "vmes-makine" and mf["machine"]["code"] == m["code"] and mf["machine"]["plc"]["edge"] == "edge-01"
    assert client.get(f"/api/machines/{m['id']}/tanim", headers=users["operator"]).status_code == 403
    assert client.get("/api/machines/999999/tanim", headers=admin).status_code == 404


def test_import_refuses_non_empty_installation(client, admin, users):
    doc = _export(client, admin)
    files = {"file": ("t.json", json.dumps(doc), "application/json")}
    r = client.post("/api/admin/tanimlar/import", headers=admin, files=files)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["valid"] is False and body["errors"] == [] and body["blocking"]["machines"] > 0
    assert "boş değil" in body["blocking_message"]
    r = client.post("/api/admin/tanimlar/import?apply=true", headers=admin, files=files)
    assert r.json()["applied"] is False
    assert client.post("/api/admin/tanimlar/import", headers=users["engineer"], files=files).status_code == 403


def test_round_trip_of_test_installation(client, admin, empty_db):
    """MES_TEST'in tanımları boş kuruluma yazılıp tekrar dışa aktarılınca aynı dosya çıkar."""
    original = _export(client, admin)
    doc, errors = parse(original)
    assert errors == [] and doc is not None
    assert check(doc) == []
    apply(empty_db, doc, user_id=None)
    again = json.loads(dump(export_definitions(empty_db)))
    assert _without_time(again) == _without_time(original)


def test_minimal_file_applies_with_references(empty_db):
    report = import_definitions(empty_db, json.dumps(_minimal()), user_id=None, dry_run=True)
    assert report.valid and report.errors == [] and report.summary["machines"] == 1 and report.summary["fault_codes"] == 2
    doc, _ = parse(_minimal())
    apply(empty_db, doc, None)
    out = json.loads(dump(export_definitions(empty_db)))
    site = out["sites"][0]
    machine = site["areas"][0]["lines"][0]["machines"][0]
    assert [e["code"] for e in out["edges"]] == ["hubbox-a", "sunucu"] and "nodered_url" not in out["edges"][1]
    assert out["downtime_reasons"][1]["parent"] == "ARIZA"
    assert [len(s["versions"]) for s in site["shifts"]] == [2, 1]
    assert site["work_patterns"][0]["shifts"] == ["V1", "V3"]
    assert site["areas"][0]["lines"][0]["plans"][1] == {"pattern": "Üretim yok", "start_date": "2027-01-01", "end_date": None}
    assert machine["plc"]["edge"] == "hubbox-a" and machine["fault_codes"][0]["reason"] == "ARIZA-HID"
    assert out["products"][0]["rates"] == [{"machine": "kp-01", "ideal_cycle_seconds": 19.5}]
    assert out["settings"]["min_downtime_seconds"] == 90
    # Migration'ın açtığı boş "Fabrika 1" dosyadaki fabrikayla değişti
    assert [s["slug"] for s in out["sites"]] == ["buzdolabi"]


def _errors(doc: dict) -> list[str]:
    parsed, errors = parse(doc)
    return errors if parsed is None else check(parsed)


@pytest.mark.parametrize("mutate, expected", [
    (lambda d: d.update(format="baska"), '"format": "vmes-tanimlar" bekleniyor'),
    (lambda d: d.update(version=2), "Desteklenmeyen dosya sürümü"),
    (lambda d: d["sites"][0]["areas"][0]["lines"][0]["machines"][0]["plc"]["tags"][0].update(address="DB1,FOO0"),
     'sites[buzdolabi].areas[mekanik-2].lines[kapi].machines[kp-01].plc.tags[total_count]: Desteklenmeyen tip "FOO"'),
    (lambda d: d["sites"][0].update(slgu="x"), "sites[buzdolabi].slgu"),
    (lambda d: d["sites"][0]["areas"][0]["lines"][0]["machines"][0]["plc"].update(edge="yok"), 'makine "kp-01": edge "yok" dosyada yok'),
    (lambda d: d["edges"].append({"code": "sunucu2", "name": "x", "kind": "local"}), "en fazla bir yerel edge"),
    (lambda d: d["downtime_reasons"][0].update(parent="ARIZA-HID"), "döngü"),
    (lambda d: d["sites"][0]["areas"][0]["lines"][0]["machines"].append(
        copy.deepcopy(d["sites"][0]["areas"][0]["lines"][0]["machines"][0])), 'makine kodu "kp-01" birden fazla'),
    (lambda d: d["sites"][0]["areas"][0]["lines"][0]["plans"][0].update(end_date=None), "plan aralıkları çakışıyor"),
    (lambda d: d["sites"][0]["work_patterns"][0]["shifts"].append("V9"), 'vardiya "V9" bu fabrikada yok'),
    (lambda d: d["sites"][0]["areas"][0]["lines"][0]["machines"][0]["fault_codes"][0].update(reason="YOK"), 'duruş nedeni "YOK" dosyada yok'),
    (lambda d: d["sites"][0]["areas"][0]["lines"][0]["machines"][0].update(state_source="tag"), "running"),
    (lambda d: d["products"][0]["rates"][0].update(machine="xx-99"), 'makine "xx-99" dosyada yok'),
])
def test_validation_errors(mutate, expected):
    doc = _minimal()
    mutate(doc)
    errors = _errors(doc)
    assert any(expected in e for e in errors), errors


def test_machine_file_is_rejected_as_definition_file():
    assert "makine dosyası" in parse({"format": "vmes-makine", "version": 1, "machine": {}})[1][0]
    assert "JSON" in parse(b"{bozuk")[1][0]


def test_fault_code_import_accepts_machine_file(client, admin):
    src = make_line_and_machine(client, admin, plc={"host": "10.0.0.5", "tags": [
        {"name": "total_count", "address": "DB1,DINT0", "role": "total_count"}]})
    reasons = {r["code"]: r["id"] for r in client.get("/api/downtime-reasons", headers=admin).json()}
    r = client.put(f"/api/machines/{src['id']}/fault-codes", headers=admin,
                   json={"codes": [{"code": 7, "plc_text": "Kapı açık", "reason_id": reasons["ARIZA-MEK"]}]})
    assert r.status_code == 200, r.text
    machine_file = client.get(f"/api/machines/{src['id']}/tanim", headers=admin).content
    # Bilinmeyen neden boş bırakılır ve uyarı verilir
    edited = json.loads(machine_file)
    edited["machine"]["fault_codes"].append({"code": 8, "reason": "BASKA-KURULUM"})

    dst = make_line_and_machine(client, admin)
    r = client.post(f"/api/machines/{dst['id']}/fault-codes/import", headers=admin,
                    files={"file": (f"vmes-makine-{unique('x')}.json", json.dumps(edited), "application/json")})
    assert r.status_code == 200, r.text
    rows = {c["code"]: c for c in r.json()["codes"]}
    assert rows[7]["reason_id"] == reasons["ARIZA-MEK"] and rows[7]["plc_text"] == "Kapı açık"
    assert rows[8]["reason_id"] is None
    assert any("BASKA-KURULUM" in w for w in r.json()["warnings"])


def test_utility_prices_block_import(empty_db):
    """Birim fiyatlar fabrikaya bağlıdır; içe aktarma fabrikaları yeniden yazdığı için dolu sayılır."""
    with empty_db.cursor() as cur:
        cur.execute("""INSERT INTO dbo.utility_prices (site_id, utility_id, month, unit_price)
                       SELECT (SELECT MIN(id) FROM dbo.sites), id, '2026-12-01', 4.5 FROM dbo.utilities WHERE code = 'electricity'""")
    report = import_definitions(empty_db, _minimal(), None, dry_run=False)
    assert report.errors == [] and report.blocking == {"utility_prices": 1} and not report.applied
