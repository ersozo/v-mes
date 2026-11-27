"""Makine arıza kodu / alarm listesi API'si (ARCHITECTURE §14.2)."""

import io

from openpyxl import Workbook, load_workbook

from conftest import make_line_and_machine

PLC = {"host": "10.0.0.5", "tags": [
    {"name": "total_count", "address": "DB1,DINT0", "role": "total_count"},
    {"name": "general", "address": "DB10,WORD0.32", "role": "alarm_bits"},
]}


def _xlsx(rows) -> bytes:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _reasons(client, admin):
    return {r["code"]: r["id"] for r in client.get("/api/downtime-reasons", headers=admin).json()}


def test_put_get_validation_and_rbac(client, admin, users):
    m = make_line_and_machine(client, admin)
    url = f"/api/machines/{m['id']}/fault-codes"
    rid = _reasons(client, admin)["ARIZA-MEK"]
    codes = [{"code": 1, "plc_text": "Acil stop", "bit_address": "db10,x0.0", "reason_id": rid},
             {"code": 111, "plc_text": "Gres düşük", "counts_as_stop": False}]
    r = client.put(url, headers=admin, json={"codes": codes})
    assert r.status_code == 200, r.text
    got = {c["code"]: c for c in r.json()["codes"]}
    assert got[1]["bit_address"] == "DB10,X0.0" and got[1]["reason_id"] == rid and got[111]["counts_as_stop"] is False
    assert client.get(url, headers=users["operator"]).status_code == 200
    assert client.put(url, headers=users["operator"], json={"codes": []}).status_code == 403

    for bad in ([{"code": 0}], [{"code": 1}, {"code": 1}], [{"code": 1, "bit_address": "DB10,WORD0"}],
                [{"code": 1, "bit_address": "DB10,X0.0"}, {"code": 2, "bit_address": "DB10,X0.0"}],
                [{"code": 1, "reason_id": 987654}]):
        assert client.put(url, headers=admin, json={"codes": bad}).status_code == 422, bad

    # Bit adresi bir koddan diğerine taşınabilir (benzersiz indeks çakışmaz); listeden çıkan kod silinir
    r = client.put(url, headers=admin, json={"codes": [{"code": 2, "bit_address": "DB10,X0.0"}, {"code": 1, "bit_address": "DB10,X0.1"}]})
    assert r.status_code == 200, r.text
    assert {c["code"]: c["bit_address"] for c in r.json()["codes"]} == {1: "DB10,X0.1", 2: "DB10,X0.0"}


def test_import_wincc_merge_preview_then_save_and_export_roundtrip(client, admin):
    m = make_line_and_machine(client, admin, plc=PLC)
    url = f"/api/machines/{m['id']}/fault-codes"
    client.put(url, headers=admin, json={"codes": [{"code": 1, "plc_text": "eski", "reason_id": _reasons(client, admin)["ARIZA-ELK"]}]})
    wincc = _xlsx([
        ["ID", "Alarm text [en-US], Alarm text", "Class", "Trigger tag", "Trigger bit", "Group"],
        [1, "ALM[001]: EMERGENCY STOP! CB1", "GENERAL", "General", 8, "<No value>"],
        [17, "ALM[017]: Thermal Breaker Tripped", "GENERAL", "General", 24, "<No value>"],
        [40, "ALM[040]:", "GENERAL", "General", 47, "<No value>"],
        [514, "ST01[002]: Sheet Loading Timeout", "Alarms_ST01", "Alarms_ST01", 9, "<No value>"],
    ])
    r = client.post(f"{url}/import", headers=admin, files={"file": ("alarms.xlsx", wincc)})
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["summary"] == {"added": 2, "updated": 1, "unchanged": 0, "skipped": 1, "total": 3, "without_bit": 1}
    assert preview["unresolved_tags"] == {"Alarms_ST01": 1}
    by = {c["code"]: c for c in preview["codes"]}
    assert by[1]["bit_address"] == "DB10,X0.0" and by[1]["reason_id"] is not None   # neden korunur
    assert by[17]["bit_address"] == "DB10,X2.0"
    assert client.get(url, headers=admin).json()["codes"][0]["plc_text"] == "eski"   # önizleme kaydetmez

    assert client.put(url, headers=admin, json={"codes": preview["codes"]}).status_code == 200
    x = client.get(f"/api/machines/{m['id']}/fault-codes.xlsx", headers=admin)
    assert x.status_code == 200 and "ariza-kodlari.xlsx" in x.headers["content-disposition"]
    rows = list(load_workbook(io.BytesIO(x.content)).active.iter_rows(values_only=True))
    assert rows[0] == ("Kod", "Metin", "Grup", "Bit adresi", "Duruş nedeni", "Duruşa sayılır")
    assert rows[1] == (1, "ALM[001]: EMERGENCY STOP! CB1", "GENERAL", "DB10,X0.0", "Elektrik arızası", "evet")

    # Excel'de düzenlenip geri yüklenen dosya: neden ve "duruşa sayılır" değişir, diğerleri aynı kalır
    edited = [list(r) for r in rows]
    edited[2][4], edited[2][5] = "Mekanik arıza", "hayır"
    preview2 = client.post(f"{url}/import", headers=admin, files={"file": ("e.xlsx", _xlsx(edited))}).json()
    assert preview2["summary"]["updated"] == 1 and preview2["summary"]["unchanged"] == 2
    c17 = next(c for c in preview2["codes"] if c["code"] == 17)
    assert c17["counts_as_stop"] is False and c17["reason_id"] == _reasons(client, admin)["ARIZA-MEK"]


def test_stats_unlisted_and_apply_to_past_downtimes(client, admin, db):
    m = make_line_and_machine(client, admin)
    reasons = _reasons(client, admin)
    with db.cursor() as cur:
        for code, ago, reason in ((5, 30, None), (5, 50, None), (5, 40 * 24, None), (6, 1, None), (77, 1, None), (5, 4, reasons["MOLA"])):
            cur.execute("""INSERT INTO dbo.downtime_logs (machine_id, start_ts, end_ts, plc_fault_code, reason_id)
                           VALUES (%s, DATEADD(hour, -%s, SYSUTCDATETIME()), DATEADD(minute, 10, DATEADD(hour, -%s, SYSUTCDATETIME())), %s, %s)""",
                        (m["id"], ago, ago, code, reason))
    db.commit()
    url = f"/api/machines/{m['id']}/fault-codes"
    client.put(url, headers=admin, json={"codes": [{"code": 5, "reason_id": reasons["ARIZA-MEK"]},
                                                   {"code": 6, "reason_id": reasons["ARIZA-MEK"], "counts_as_stop": False}]})
    body = client.get(url, headers=admin).json()
    by = {c["code"]: c for c in body["codes"]}
    assert (by[5]["downtimes"], by[5]["unassigned"]) == (3, 2)      # 40 gün önceki sayılmaz
    assert body["unlisted"] == [{"code": 77, "downtimes": 1, "total_seconds": 600}]

    assert client.post(f"{url}/apply", headers=admin, json={"days": 1}).json() == {"updated": 0}
    assert client.post(f"{url}/apply", headers=admin, json={"days": 7}).json() == {"updated": 2}   # 6 duruşa sayılmıyor
    with db.cursor() as cur:
        cur.execute("SELECT plc_fault_code, reason_id, reason_source FROM dbo.downtime_logs WHERE machine_id = %s ORDER BY start_ts DESC", (m["id"],))
        rows = cur.fetchall()
    assert [r["reason_source"] for r in rows if r["plc_fault_code"] == 5 and r["reason_id"] == reasons["ARIZA-MEK"]] == ["plc", "plc"]
    assert any(r["plc_fault_code"] == 5 and r["reason_id"] == reasons["MOLA"] for r in rows)   # dolu neden değişmez
    assert client.post(f"{url}/apply", headers=admin, json={"days": 0}).status_code == 422


def test_unmapped_codes_for_machine_detail(client, admin, users, db):
    m = make_line_and_machine(client, admin)
    reasons = _reasons(client, admin)
    with db.cursor() as cur:
        # 5: eşlenmiş (gösterilmez), 6: listede ama nedensiz, 7: uyarı (gösterilmez), 8: listede yok (iki duruş, biri elle atanmış)
        for code, ago, reason in ((5, 1, None), (6, 2, None), (7, 3, None), (8, 4, None), (8, 5, reasons["MOLA"])):
            cur.execute("""INSERT INTO dbo.downtime_logs (machine_id, start_ts, end_ts, plc_fault_code, reason_id)
                           VALUES (%s, DATEADD(hour, -%s, SYSUTCDATETIME()), DATEADD(minute, 5, DATEADD(hour, -%s, SYSUTCDATETIME())), %s, %s)""",
                        (m["id"], ago, ago, code, reason))
    db.commit()
    client.put(f"/api/machines/{m['id']}/fault-codes", headers=admin, json={"codes": [
        {"code": 5, "reason_id": reasons["ARIZA-MEK"]}, {"code": 6, "plc_text": "Hava basıncı düşük"}, {"code": 7, "counts_as_stop": False}]})
    r = client.get(f"/api/machines/{m['id']}/fault-codes/unmapped", headers=users["operator"])
    assert r.status_code == 200
    got = [{k: x[k] for k in ("code", "plc_text", "listed", "downtimes", "unassigned", "total_seconds")} for x in r.json()]
    assert got == [{"code": 8, "plc_text": None, "listed": False, "downtimes": 2, "unassigned": 1, "total_seconds": 600},
                   {"code": 6, "plc_text": "Hava basıncı düşük", "listed": True, "downtimes": 1, "unassigned": 1, "total_seconds": 300}]
