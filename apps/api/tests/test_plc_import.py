"""TIA DB içe aktarma — kullanıcının mekanik.xlsx dosyasıyla aynı yapıda sentetik veri."""

import io

from openpyxl import Workbook

from mes_api.plc import TagDefinition
from mes_api.plc_import import parse_rows, read_text, read_xlsx, suggest_name

# mekanik.xlsx düzeni: A boş, B ad, C tip, D ofset; ilk satırda DB adı
MEKANIK = [
    [None, "db200", None, "db200.0"],
    [None, "Static", None, "offset"],
    [None, "MODEL_ADI", "String", "16.0"],
    [None, "MakinaIstasyonData", "Array[1..30] of Struct", "892.0"],
    [None, "MakinaIstasyonData[1]", "Struct", "892.0"],
    [None, "girisSensoru", "Bool", "892.0"],
    [None, "cikisSensoru", "Bool", "892.1"],
    [None, "kosuBiti", None, "892.2"],
    [None, "sonsuzSayici", "UInt", "896.0"],
    [None, "MakinaIstasyonData[2]", "Struct", "902.0"],
    [None, "girisSensoru", "Bool", "902.0"],
    [None, "cikisSensoru", "Bool", "902.1"],
    [None, "kosuBiti", None, "902.2"],
    [None, "sonsuzSayici", "UInt", "906.0"],
]


def test_mekanik_layout():
    r = parse_rows(MEKANIK)
    assert r["db_number"] == 200
    by_path = {x["path"]: x for x in r["rows"]}
    assert by_path["MakinaIstasyonData[1].girisSensoru"]["address"] == "DB200,X892.0"
    assert by_path["MakinaIstasyonData[1].cikisSensoru"]["address"] == "DB200,X892.1"
    kosu = by_path["MakinaIstasyonData[2].kosuBiti"]
    assert kosu["address"] == "DB200,X902.2" and "Bool varsayıldı" in kosu["note"] and kosu["suggested_role"] == "running_candidate"
    sayac = by_path["MakinaIstasyonData[2].sonsuzSayici"]
    assert sayac["address"] == "DB200,WORD906" and sayac["suggested_role"] == "total_count_candidate"
    model = by_path["MODEL_ADI"]
    assert not model["supported"] and "String" in model["note"]
    assert sayac["name"] == "makina_istasyon_data_2_sonsuz_sayici"
    # Önerilen adresler sistemin kendi doğrulamasından geçer (UInt sayaç → WORD, toplam sayaç rolüne uygun)
    TagDefinition(name=sayac["name"], address=sayac["address"], role="total_count")
    TagDefinition(name=kosu["name"], address=kosu["address"], role="running")
    assert len([x for x in r["rows"] if x["supported"]]) == 8
    # Dizi elemanındaki koşu biti istasyon numarasıyla önerilir; diğer alanlar istasyon sinyali değildir
    assert kosu["suggested_station"] == 2 and by_path["MakinaIstasyonData[1].kosuBiti"]["suggested_station"] == 1
    assert by_path["MakinaIstasyonData[2].girisSensoru"]["suggested_station"] is None
    assert sayac["suggested_station"] is None
    TagDefinition(name=kosu["name"], address=kosu["address"], role="process", station=2, station_signal="running")


def test_xlsx_roundtrip_and_db_override():
    wb = Workbook()
    for row in MEKANIK:
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    r = parse_rows(read_xlsx(buf.getvalue()), db_number=300)
    assert r["db_number"] == 300
    assert {x["address"] for x in r["rows"] if x["supported"]} >= {"DB300,X892.0", "DB300,WORD896"}


def test_pasted_tia_db_editor_rows():
    # DB editöründen kopyalanan satırlar: Ad, Tip, Ofset, Başlangıç değeri, ...
    text = "Name\tData type\tOffset\tStart value\nToplamAdet\tDInt\t0.0\t0\nHurdaAdet\tDInt\t4.0\t0\nCalisiyor\tBool\t8.0\tfalse\nSicaklik\tReal\t10.0\t0.0\nBaslangic\tDTL\t14.0\t\n"
    r = parse_rows(read_text(text), db_number=10)
    by = {x["path"]: x for x in r["rows"]}
    assert by["ToplamAdet"]["address"] == "DB10,DINT0" and by["ToplamAdet"]["suggested_role"] == "total_count_candidate"
    assert by["HurdaAdet"]["suggested_role"] == "scrap_count_candidate"
    assert by["Calisiyor"]["address"] == "DB10,X8.0" and by["Calisiyor"]["suggested_role"] == "running_candidate"
    assert by["Calisiyor"]["suggested_station"] is None     # dizi elemanı değil
    assert by["Sicaklik"]["address"] == "DB10,REAL10"
    assert not by["Baslangic"]["supported"]


def test_missing_db_number_and_optimized_db():
    r = parse_rows([["Sayac", "DInt", "0.0"]])
    assert r["db_number"] is None and not r["rows"][0]["supported"]
    r2 = parse_rows([["Sayac", "DInt"], ["Motor", "Bool"]])     # optimize DB: ofset yok
    assert r2["rows"] == [] and any("optimize" in w for w in r2["warnings"])


def test_role_suggestion_does_not_misfire():
    from mes_api.plc_import import _suggest_role

    assert _suggest_role("ReduktorSicaklik", "DINT") == "process"
    assert _suggest_role("NOK_Adet", "DINT") == "scrap_count_candidate"
    assert _suggest_role("kosuBiti", "WORD") == "process"      # çalışıyor adayı yalnızca bit için
    assert _suggest_role("ArizaKodu", "WORD") == "fault_code_candidate"
    assert _suggest_role("Alarm.Bitler[0]", "X") == "process"   # arıza bitleri bu aşamada değil


def test_suggest_name():
    assert suggest_name("MakinaIstasyonData[7].sonsuzSayici") == "makina_istasyon_data_7_sonsuz_sayici"
    assert suggest_name("Çıkış Sensörü") == "cikis_sensoru"
    assert suggest_name("1.Istasyon") == "t_1_istasyon"


# --- TIA "Print → PDF" -------------------------------------------------------------------------------------------------
from mes_api.plc_import import parse_pdf, parse_pdf_layout  # noqa: E402
from tests.tia_pdf import make_pdf  # noqa: E402

HEADER = "Name                          Data type              Offset   Start value   Retain   Comment"
# Gerçek bir TIA çıktısından (DB200) alınmış yerleşim
DEMO = [
    "vesOfis / PLC_1 [CPU 1215C DC/DC/DC] / Program blocks",
    "db_200_demo [DB200]",
    "Name                       db_200_demo                                   Number                      200",
    HEADER,
    "      Static",
    "          Start                 Bool                    0.0      false         False",
    "          Sayı                  Word                   2.0      16#0          False    toplam sayaç",
]
NESTED = [
    "mekanik [DB200]",
    HEADER,
    "      Static",
    "          MODEL_ADI             String                 16.0     ''            False",
    "          MakinaIstasyonData    Array[1..30] of Struct 892.0",
    "              MakinaIstasyonData[1]  Struct            892.0",
    "                  girisSensoru  Bool                   892.0    false         False",
    "                  kosuBiti      Bool                   892.2    false         False    istasyon koşuyor",
    "                  sonsuzSayici  UInt                   896.0    0             False",
    "              MakinaIstasyonData[2]  Struct            902.0",
    "                  kosuBiti      Bool                   902.2    false         False",
    "          Alarm                 Struct                 1200.0",
    "              Bitler            Array[0..1] of Bool    1200.0",
    "                  Bitler[0]     Bool                   1200.0   false         False",
    "                  Bitler[1]     Bool                   1200.1   false         False",
    "          ToplamAdet            DInt                   1202.0   0             False",
]


def test_pdf_demo_layout():
    r = parse_pdf(make_pdf([DEMO]))
    assert r["db_number"] == 200 and r["warnings"] == []
    assert [(x["path"], x["address"]) for x in r["rows"]] == [("Start", "DB200,X0.0"), ("Sayı", "DB200,WORD2")]
    assert r["rows"][1]["name"] == "sayi"


def test_pdf_nested_structs_follow_indentation():
    entries, db, warnings = parse_pdf_layout(["\n".join(NESTED)])
    r = parse_pdf(make_pdf([NESTED]))
    by = {x["path"]: x for x in r["rows"]}
    assert db == 200 and not warnings
    assert by["MakinaIstasyonData[1].kosuBiti"]["address"] == "DB200,X892.2"
    assert by["MakinaIstasyonData[1].kosuBiti"]["suggested_station"] == 1
    assert by["MakinaIstasyonData[2].kosuBiti"]["suggested_station"] == 2
    assert by["MakinaIstasyonData[1].sonsuzSayici"]["address"] == "DB200,WORD896"
    assert by["Alarm.Bitler[1]"]["address"] == "DB200,X1200.1"
    assert "Alarm.Bitler" not in by           # elemanları listelenmiş dizinin kendisi satır olmaz
    assert by["ToplamAdet"]["address"] == "DB200,DINT1202"    # struct bittikten sonra kök seviyeye döner
    assert not by["MODEL_ADI"]["supported"]
    assert "MakinaIstasyonData" not in by     # struct dizisi: yalnızca alanları


def test_pdf_page_break_keeps_hierarchy():
    page1, page2 = NESTED[:7], ["mekanik [DB200]", HEADER, *NESTED[7:]]
    r = parse_pdf(make_pdf([page1, page2]))
    paths = [x["path"] for x in r["rows"]]
    assert "MakinaIstasyonData[1].sonsuzSayici" in paths and "MakinaIstasyonData[2].kosuBiti" in paths and "ToplamAdet" in paths


def test_pdf_db_override_optimized_and_multiple_dbs():
    assert parse_pdf(make_pdf([DEMO]), db_number=5)["rows"][0]["address"] == "DB5,X0.0"
    optimized = parse_pdf(make_pdf([["x [DB3]", "Name             Data type       Start value", "  Sayac          DInt            0"]]))
    assert optimized["rows"] == [] and any("Offset sütunu yok" in w for w in optimized["warnings"])
    unknown = parse_pdf(make_pdf([["merhaba dünya"]]))
    assert unknown["rows"] == [] and any("başlığı" in w for w in unknown["warnings"])
    two = parse_pdf(make_pdf([DEMO, ["diger [DB201]", HEADER, "      Static", "          Baska    Bool   0.0  false"]]))
    assert [x["path"] for x in two["rows"]] == ["Start", "Sayı"] and any("DB201" in w for w in two["warnings"])


def test_word_arrays_become_alarm_bit_tags():
    rows = [
        [None, "AlarmDB", None, "db10.0"],
        [None, "Static", None, "offset"],
        [None, "General", "Array[0..31] of Word", "0.0"],
        [None, "Alarms_ST01", "Array[1..4] of Int", "64.0"],
        [None, "Tek", "Array[0..0] of Word", "72.0"],
        [None, "Cok", "Array[0..300] of Word", "74.0"],
        [None, "Iki", "Array[0..1, 0..1] of Word", "676.0"],
        [None, "Bitler", "Array[0..15] of Bool", "684.0"],
    ]
    by = {x["path"]: x for x in parse_rows(rows)["rows"]}
    g = by["General"]
    assert g["address"] == "DB10,WORD0.32" and g["supported"] and g["suggested_role"] == "alarm_bits_candidate"
    TagDefinition(name=g["name"], address=g["address"], role="alarm_bits")
    assert by["Alarms_ST01"]["address"] == "DB10,INT64.4"
    assert by["Tek"]["address"] == "DB10,WORD72"
    assert not by["Cok"]["supported"] and "300" not in (by["Cok"]["address"] or "")
    assert not by["Iki"]["supported"]
    assert not by["Bitler"]["supported"] and "ayrı satırlar" in by["Bitler"]["note"]


def test_lreal_rows_are_imported_and_counters_suggested():
    rows = [["UretimSayaci", "LReal", "16.0"], ["HurdaAdet", "LReal", "24.0"], ["Basinc", "LReal", "32.0"],
            ["Uzun", "LInt", "40.0"]]
    by = {x["path"]: x for x in parse_rows(rows, db_number=300)["rows"]}
    assert by["UretimSayaci"]["address"] == "DB300,LREAL16"
    assert by["UretimSayaci"]["suggested_role"] == "total_count_candidate"
    assert by["HurdaAdet"]["suggested_role"] == "scrap_count_candidate"
    assert by["Basinc"]["address"] == "DB300,LREAL32" and by["Basinc"]["suggested_role"] == "process"
    assert by["Uzun"]["address"] is None
    TagDefinition(name="uretim_sayaci", address=by["UretimSayaci"]["address"], role="total_count")
