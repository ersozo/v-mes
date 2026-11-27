"""Arıza kodu / alarm listesi içe aktarma — WinCC "Discrete alarms" dışa aktarımıyla aynı yapıda sentetik veri."""

from mes_api.fault_codes import clean_text, find_columns, merge, parse_code_rows

WINCC_HEADER = ["ID", "Alarm text [en-US], Alarm text", "Class", "Trigger tag", "Trigger bit", "Acknowledgement tag",
                "Acknowledgement bit", "PLC acknowledgement tag", "PLC acknowledgement bit", "Group", "Report",
                "Info text [en-US], Info text"]


def wincc(id_, text, cls, tag, bit):
    return [str(id_), text, cls, tag, str(bit), "<No value>", "0", "<No value>", "0", "<No value>", "False", "<No value>"]


ROWS = [
    WINCC_HEADER,
    wincc(1, "ALM[001]: EMERGENCY STOP! CB1", "GENERAL", "General", 8),
    wincc(17, "ALM[017]: CB1 24VDC Power Supplier Thermal Breaker Tripped [25QM1]", "GENERAL", "General", 24),
    wincc(125, 'ALM[125]: Sinamics Power Feeder 1 Alarm [<field ref="0" />] ', "GENERAL", "General", 116),
    wincc(793, "ST05[025]:", "Alarms_ST05", "Alarms_ST05", 16),                      # boş yer tutucu
    wincc(514, "ST01[002]: Sheet Loading Timeout", "Alarms_ST01", "Alarms_ST01", 9),
    wincc(1089, "ST2 ARKA CENTIK ASANSOR ASAGIDA SENSORU GORMUYOR DI211.1", "GENERAL", "HMI_ALARM_ALARM_WORD1", 8),
    wincc(1534, "<No value>", "GENERAL", "HMI_ALARM_ALARM_WORD28", 5),               # metinsiz
]
# Makinedeki alarm_bits tag'leri: ad → (DB, başlangıç baytı, word sayısı). Adlar HMI tag adının tag-adı biçimi.
TAGS = {"general": (10, 0, 32), "alarms_st01": (10, 64, 4), "hmi_alarm_alarm_word1": (10, 200, 1)}
REASONS = {"mekanik arıza": 1, "ariza-mek": 1, "elektrik arızası": 2}


def test_wincc_columns_and_text_cleanup():
    hi, cols = find_columns(ROWS)
    assert hi == 0 and (cols.code, cols.text, cols.group, cols.trigger_tag, cols.trigger_bit) == (0, 1, 2, 3, 4)
    assert clean_text('ALM[125]: Sinamics Power Feeder 1 Alarm [<field ref="0" />] ') == "ALM[125]: Sinamics Power Feeder 1 Alarm"
    assert clean_text("ST05[025]:") is None and clean_text("<No value>") is None


def test_wincc_rows_resolve_to_absolute_bit_addresses():
    r = parse_code_rows(ROWS, TAGS, REASONS)
    by = {x.code: x for x in r.rows}
    assert sorted(by) == [1, 17, 125, 514, 1089] and r.skipped == 2
    assert by[1].bit_address == "DB10,X0.0"          # tetik biti 8 → DBX0.0
    assert by[17].bit_address == "DB10,X2.0"         # 24 → word 1, bit 8 → bayt 2
    assert by[125].bit_address == "DB10,X15.4"       # 116 → word 7, bit 4 (k < 8) → bayt 2*7+1 = 15
    assert by[514].bit_address == "DB10,X64.1"       # 9 → bayt 64, bit 1
    assert by[1089].bit_address == "DB10,X200.0"
    assert by[1].plc_group == "GENERAL" and by[1].reason_id is None and by[1].counts_as_stop is None
    assert not r.unresolved_tags


def test_unknown_trigger_tag_keeps_text_without_bit_and_warns():
    r = parse_code_rows(ROWS, {"general": (10, 0, 32)}, REASONS)
    by = {x.code: x for x in r.rows}
    assert by[514].bit_address is None and by[514].plc_text == "ST01[002]: Sheet Loading Timeout"
    assert r.unresolved_tags == {"Alarms_ST01": 1, "HMI_ALARM_ALARM_WORD1": 1}
    assert any('"Alarms_ST01"' in w for w in r.warnings)


def test_bit_outside_tag_is_reported():
    r = parse_code_rows([WINCC_HEADER, wincc(600, "ST01[099]: x", "A", "Alarms_ST01", 64)], TAGS, REASONS)
    assert r.rows[0].bit_address is None and "4 word" in r.warnings[0]


def test_own_export_format_with_reason_and_counts_as_stop():
    rows = [
        ["Kod", "Metin", "Grup", "Bit adresi", "Duruş nedeni", "Duruşa sayılır"],
        [1, "ALM[001]: Acil stop", "GENERAL", "db10,x0.0", "Mekanik arıza", "evet"],
        [6, "ALM[006]: Vakum düşük", None, None, "ARIZA-MEK", None],
        [111, "ALM[111]: Gres seviyesi düşük", None, "DB10,X13.6", None, "hayır"],
        [7, "Hava basıncı", None, "DB10,WORD0", "Yok böyle neden", None],
    ]
    r = parse_code_rows(rows, {}, REASONS)
    by = {x.code: x for x in r.rows}
    assert by[1].bit_address == "DB10,X0.0" and by[1].reason_id == 1 and by[1].counts_as_stop is True
    assert by[6].reason_id == 1 and by[6].has_reason
    assert by[111].counts_as_stop is False and not by[111].has_reason
    assert by[7].reason_id is None and by[7].bit_address is None
    assert any("X tipinde" in w for w in r.warnings) and any('"Yok böyle neden"' in w for w in r.warnings)


def test_merge_keeps_existing_reason_and_codes_missing_from_file():
    existing = [
        {"code": 1, "plc_text": "eski", "plc_group": None, "bit_address": "DB10,X0.0", "reason_id": 2, "counts_as_stop": True},
        {"code": 99, "plc_text": "elle eklendi", "plc_group": None, "bit_address": None, "reason_id": 1, "counts_as_stop": True},
        {"code": 514, "plc_text": "ST01[002]: Sheet Loading Timeout", "plc_group": "Alarms_ST01", "bit_address": "DB10,X64.1",
         "reason_id": None, "counts_as_stop": True},
    ]
    out = merge(existing, parse_code_rows(ROWS, TAGS, REASONS))
    by = {c["code"]: c for c in out["codes"]}
    assert by[1]["plc_text"] == "ALM[001]: EMERGENCY STOP! CB1" and by[1]["reason_id"] == 2   # neden korunur
    assert by[99]["plc_text"] == "elle eklendi"                                                 # dosyada yok → korunur
    assert by[17]["counts_as_stop"] is True and by[17]["reason_id"] is None
    assert out["summary"] == {"added": 3, "updated": 1, "unchanged": 1, "skipped": 2, "total": 6, "without_bit": 1}


def test_merge_reason_from_file_overrides_and_bit_conflict_is_cleared():
    existing = [{"code": 5, "plc_text": "a", "plc_group": None, "bit_address": "DB10,X0.0", "reason_id": 2, "counts_as_stop": True}]
    rows = [["Kod", "Metin", "Bit adresi", "Duruş nedeni", "Duruşa sayılır"],
            [5, "a", None, "Mekanik arıza", "hayır"],
            [6, "b", "DB10,X0.0", None, None],
            [6, "b2", None, None, None]]
    out = merge(existing, parse_code_rows(rows, {}, REASONS))
    by = {c["code"]: c for c in out["codes"]}
    assert by[5]["reason_id"] == 1 and by[5]["counts_as_stop"] is False
    assert by[6]["plc_text"] == "b2"
    assert by[6]["bit_address"] is None and any("DB10,X0.0" in w for w in out["warnings"])
    assert any("birden fazla" in w for w in out["warnings"])


def test_missing_header():
    r = parse_code_rows([["a", "b"], [1, 2]], {}, {})
    assert not r.rows and "Başlık" in r.warnings[0]
