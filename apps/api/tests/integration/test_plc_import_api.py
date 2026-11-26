import io

from openpyxl import Workbook

from tests.tia_pdf import make_pdf


def xlsx(rows) -> bytes:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


ROWS = [[None, "db200"], [None, "MakinaIstasyonData[7]", "Struct", "952.0"], [None, "kosuBiti", None, "952.2"], [None, "sonsuzSayici", "UInt", "956.0"]]


def test_upload_xlsx(client, users):
    r = client.post("/api/plc/import", headers=users["engineer"],
                    files={"file": ("mekanik.xlsx", xlsx(ROWS), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["db_number"] == 200
    assert {x["address"] for x in body["rows"]} == {"DB200,X952.2", "DB200,WORD956"}


def test_upload_tia_pdf(client, users):
    def row(name: str, typ: str, off: str, start: str) -> str:   # sütunlar başlıkla aynı konumda başlar
        return f"{'    ' + name:<21}{typ:<14}{off:<9}{start}"

    pdf = make_pdf([["olma_ust [DB200]", "Name                 Data type     Offset   Start value", "  Static",
                     row("ist5_kosu", "Bool", "952.2", "false"), row("ist5_sayac", "Word", "956.0", "16#0")]])
    r = client.post("/api/plc/import", headers=users["engineer"], files={"file": ("olmaUstPanel.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["db_number"] == 200 and [x["address"] for x in body["rows"]] == ["DB200,X952.2", "DB200,WORD956"]
    bad = client.post("/api/plc/import", headers=users["admin"], files={"file": ("bozuk.pdf", b"%PDF-1.4 bozuk", "application/pdf")})
    assert bad.status_code == 422 and ".pdf" in bad.json()["detail"]


def test_paste_text_with_db_override(client, users):
    r = client.post("/api/plc/import", headers=users["admin"], data={"text": "ToplamAdet\tDInt\t0.0\nCalisiyor\tBool\t4.0", "db_number": "5"})
    assert [x["address"] for x in r.json()["rows"]] == ["DB5,DINT0", "DB5,X4.0"]


def test_validation_and_permissions(client, users):
    assert client.post("/api/plc/import", headers=users["admin"], data={}).status_code == 422
    assert client.post("/api/plc/import", headers=users["operator"], data={"text": "a\tDInt\t0.0"}).status_code == 403
    big = b"x" * (2 * 1024 * 1024 + 10)
    assert client.post("/api/plc/import", headers=users["admin"], files={"file": ("big.csv", big, "text/csv")}).status_code == 413
    assert client.post("/api/plc/import", headers=users["admin"], files={"file": ("bozuk.xlsx", b"PK\x03\x04bozuk", "application/octet-stream")}).status_code == 422
