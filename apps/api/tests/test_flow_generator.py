import json

from mes_api.flows.generator import (
    MqttOptions,
    LineSpec,
    MachineSpec,
    TagSpec,
    build_managed_flows,
    diff_managed,
    edge_tab_id,
    line_tab_id,
    merge_into_existing,
)


def machine(code: str, poll_ms: int = 1000, edge: str = "edge-01") -> MachineSpec:
    return MachineSpec(
        code=code, name=code.upper(), edge=edge, host="192.168.10.21", port=102, rack=0, slot=1, poll_ms=poll_ms,
        tags=(TagSpec("total_count", "DB1,DINT0"), TagSpec("running", "DB1,X8.0")),
    )


def line(line_id: int, *machines: MachineSpec, site: str = "buzdolabi", area: str = "mekanik-1") -> LineSpec:
    return LineSpec(id=line_id, site_slug=site, area_slug=area, slug=f"hat-{line_id}", name=f"Hat {line_id}", machines=machines)


def by_type(nodes, t):
    return [n for n in nodes if n["type"] == t]


def test_deterministic_output():
    lines = [line(1, machine("cnc-01"), machine("cnc-02"))]
    assert json.dumps(build_managed_flows(lines, "edge-01")) == json.dumps(build_managed_flows(lines, "edge-01"))


def test_structure_per_machine_and_tab():
    nodes = build_managed_flows([line(1, machine("cnc-01"), machine("cnc-02"))], "edge-01")
    tabs = {n["id"] for n in by_type(nodes, "tab")}
    assert tabs == {edge_tab_id("edge-01"), line_tab_id(1)}
    assert len(by_type(nodes, "s7 endpoint")) == 2
    assert len(by_type(nodes, "s7 in")) == 2
    assert len(by_type(nodes, "mqtt-broker")) == 2  # edge + hat
    ids = [n["id"] for n in nodes]
    assert len(ids) == len(set(ids)), "ID çakışması"
    # Tüm düğümler bir yönetilen sekmeye ait
    assert all(n["type"] == "tab" or n["z"] in tabs for n in nodes)
    # Tüm bağlantılar var olan düğümlere gider
    for n in nodes:
        for out in n.get("wires", []):
            assert all(w in ids for w in out)


def test_endpoint_config_for_s7_1500():
    nodes = build_managed_flows([line(1, machine("cnc-01", poll_ms=500))], "edge-01")
    ep = by_type(nodes, "s7 endpoint")[0]
    assert ep["connmode"] == "rack-slot" and ep["rack"] == "0" and ep["slot"] == "1"
    assert ep["cycletime"] == "500"
    assert ep["vartable"] == [{"addr": "DB1,DINT0", "name": "total_count"}, {"addr": "DB1,X8.0", "name": "running"}]
    s7in = by_type(nodes, "s7 in")[0]
    assert s7in["mode"] == "all" and s7in["diff"] is False


def test_topics_embedded_in_functions():
    nodes = build_managed_flows([line(1, machine("cnc-01"))], "edge-01")
    funcs = " ".join(n["func"] for n in by_type(nodes, "function"))
    # Hat topic'te yok: {site}/{area}/{machine}/...
    assert '"buzdolabi/mekanik-1/cnc-01/telemetry"' in funcs
    assert '"buzdolabi/mekanik-1/cnc-01/status"' in funcs
    assert '"buzdolabi/_edge/edge-01/heartbeat"' in funcs
    assert "factory/" not in funcs and "hat-1/cnc-01" not in funcs


def test_online_state_key_follows_status_topic():
    # Topic değişince (alan kısa adı) flow context'teki eski "çevrimiçi" değeri yeni topic'e retained status'u engellememeli
    def funcs(area):
        return " ".join(n["func"] for n in by_type(build_managed_flows([line(1, machine("cnc-01"), area=area)], "edge-01"), "function"))
    assert '"online:buzdolabi/mekanik-1/cnc-01/status"' in funcs("mekanik-1")
    assert '"online:buzdolabi/mekanik-2/cnc-01/status"' in funcs("mekanik-2")


def test_heartbeat_per_site_of_edge_machines():
    lines = [
        line(1, machine("cnc-01"), site="buzdolabi"),
        line(2, machine("cnc-02"), site="camasir", area="mekanik-1"),
        line(3, machine("cnc-03", edge="edge-02"), site="kurutucu"),
    ]
    hb = next(n for n in by_type(build_managed_flows(lines, "edge-01"), "function") if n["name"] == "heartbeat")
    assert '"buzdolabi/_edge/edge-01/heartbeat"' in hb["func"] and '"camasir/_edge/edge-01/heartbeat"' in hb["func"]
    assert "kurutucu" not in hb["func"]
    # Makinesi olmayan edge sinyal yayınlamaz (boş mesaj listesi)
    empty = next(n for n in by_type(build_managed_flows(lines, "edge-09"), "function") if n["name"] == "heartbeat")
    assert "return [[]];" in empty["func"]


def test_mqtt_credentials_come_from_env():
    nodes = build_managed_flows([line(1, machine("cnc-01"))], "edge-01")
    for b in by_type(nodes, "mqtt-broker"):
        assert b["broker"] == "${MQTT_HOST}"
        assert b["credentials"] == {"user": "${MQTT_USER}", "password": "${MQTT_PASSWORD}"}


def test_other_edges_and_empty_lines_are_excluded():
    lines = [line(1, machine("cnc-01")), line(2, machine("cnc-02", edge="edge-02")), line(3)]
    tabs = {n["id"] for n in by_type(build_managed_flows(lines, "edge-01"), "tab")}
    assert tabs == {edge_tab_id("edge-01"), line_tab_id(1)}


def test_one_gateway_per_machine_same_line():
    # Aynı hattaki iki makine, her biri kendi HUBBOX'ında: her edge yalnızca kendi makinesini okur
    l = line(1, machine("m-01", edge="hubbox-01"), machine("m-02", edge="hubbox-02"))
    e1 = build_managed_flows([l], "hubbox-01")
    e2 = build_managed_flows([l], "hubbox-02")
    assert [n["name"].split(" @")[0] for n in by_type(e1, "s7 endpoint")] == ["m-01"]
    assert [n["name"].split(" @")[0] for n in by_type(e2, "s7 endpoint")] == ["m-02"]
    assert "buzdolabi/_edge/hubbox-02/heartbeat" in json.dumps(e2) and "hubbox-01" not in json.dumps(e2)
    # Aynı PLC adresi (her HUBBOX'ın kendi izole ağı) sorun değil
    assert by_type(e1, "s7 endpoint")[0]["address"] == by_type(e2, "s7 endpoint")[0]["address"]


def test_merge_keeps_user_flows_and_diff_detects_changes():
    user_tab = {"id": "abc", "type": "tab", "label": "Benim akışım"}
    user_node = {"id": "def", "type": "inject", "z": "abc", "wires": []}
    v1 = build_managed_flows([line(1, machine("cnc-01")), line(2, machine("pres-01"))], "edge-01")
    deployed = merge_into_existing([user_tab, user_node], v1)
    assert user_tab in deployed and user_node in deployed

    # Node-RED GET /flows credentials döndürmez
    as_returned = [{k: v for k, v in n.items() if k != "credentials"} for n in deployed]
    assert not diff_managed(as_returned, v1).has_changes

    v2 = build_managed_flows([line(1, machine("cnc-01", poll_ms=250)), line(3, machine("cnc-09"))], "edge-01")
    d = diff_managed(as_returned, v2)
    assert d.changed_tabs == [line_tab_id(1)]
    assert d.added_tabs == [line_tab_id(3)]
    assert d.removed_tabs == [line_tab_id(2)]
    assert d.unchanged_tabs == [edge_tab_id("edge-01")]

    redeployed = merge_into_existing(as_returned, v2)
    assert not any(n.get("z") == line_tab_id(2) or n["id"] == line_tab_id(2) for n in redeployed)
    assert user_tab in redeployed


def test_unchanged_tabs_reuse_existing_nodes_without_credentials():
    v1 = build_managed_flows([line(1, machine("cnc-01")), line(2, machine("pres-01"))], "edge-01")
    as_returned = [{k: v for k, v in n.items() if k != "credentials"} for n in v1]
    v2 = build_managed_flows([line(1, machine("cnc-01", poll_ms=250)), line(2, machine("pres-01"))], "edge-01")
    merged = merge_into_existing(as_returned, v2)
    brokers = {n["z"]: n for n in merged if n["type"] == "mqtt-broker"}
    # Değişen hat yeni düğümlerle (credentials dahil), değişmeyenler mevcut hâliyle gider
    assert "credentials" in brokers[line_tab_id(1)]
    assert "credentials" not in brokers[line_tab_id(2)]
    assert "credentials" not in brokers[edge_tab_id("edge-01")]
    assert len(merged) == len(v2)


def test_tls_option_adds_tls_config_per_tab():
    nodes = build_managed_flows([line(1, machine("cnc-01"))], "edge-01", MqttOptions(tls=True, port=8883))
    tls = by_type(nodes, "tls-config")
    brokers = by_type(nodes, "mqtt-broker")
    assert len(tls) == len(brokers) == 2
    for b in brokers:
        assert b["usetls"] is True and b["port"] == "8883"
        assert any(t["id"] == b["tls"] and t["z"] == b["z"] and t["ca"] == "${MQTT_CA_FILE}" for t in tls)
    # Varsayılan: TLS yok, tls-config düğümü yok
    assert not by_type(build_managed_flows([line(1, machine("cnc-01"))], "edge-01"), "tls-config")


def inline(**kw):
    base = dict(mode="inline", host="10.146.0.50", user="hubbox-edge", password="s3cret", secret="k")
    return MqttOptions(**{**base, **kw})


def test_inline_mode_writes_literal_broker_and_credentials():
    nodes = build_managed_flows([line(1, machine("cnc-01"))], "edge-01", inline())
    for b in by_type(nodes, "mqtt-broker"):
        assert b["broker"] == "10.146.0.50" and b["port"] == "1883"
        assert b["credentials"] == {"user": "hubbox-edge", "password": "s3cret"}
        assert len(b["mesCredentialFingerprint"]) == 16 and "s3cret" not in b["mesCredentialFingerprint"]
    assert "${" not in json.dumps([n for n in nodes if n["type"] == "mqtt-broker"])


def test_password_change_is_visible_in_diff_even_though_credentials_are_not():
    v1 = build_managed_flows([line(1, machine("cnc-01"))], "edge-01", inline())
    as_returned = [{k: v for k, v in n.items() if k != "credentials"} for n in v1]
    assert not diff_managed(as_returned, build_managed_flows([line(1, machine("cnc-01"))], "edge-01", inline())).has_changes
    d = diff_managed(as_returned, build_managed_flows([line(1, machine("cnc-01"))], "edge-01", inline(password="yeni")))
    assert set(d.changed_tabs) == {line_tab_id(1), edge_tab_id("edge-01")}


def test_inline_mode_validation():
    import pytest

    with pytest.raises(ValueError):
        MqttOptions(mode="inline", host="h")              # kullanıcı/şifre eksik
    with pytest.raises(ValueError):
        inline(tls=True)                                  # TLS için edge'deki CA yolu gerekli
    nodes = build_managed_flows([line(1, machine("cnc-01"))], "edge-01", inline(tls=True, port=8883, ca_file="/data/certs/ca.crt"))
    assert all(t["ca"] == "/data/certs/ca.crt" for t in by_type(nodes, "tls-config"))


def _normalize(m: MachineSpec) -> str:
    nodes = build_managed_flows([line(1, m)], "edge-01")
    return next(n["func"] for n in by_type(nodes, "function") if n["name"].endswith("→ telemetry"))


def test_alarm_tags_are_decoded_into_alarms_field_only_when_present():
    plain = _normalize(machine("cnc-01"))
    assert "ALARM_TAGS" not in plain and "alarms" not in plain   # alarm'sız makinelerin akışı değişmez
    m = MachineSpec(code="olma-1", name="Olma", edge="edge-01", host="10.0.0.5", port=102, rack=0, slot=1, poll_ms=1000,
                    tags=(TagSpec("total_count", "DB1,DINT0", "total_count"),
                          TagSpec("alarms_general", "DB10,WORD0.32", "alarm_bits"),
                          TagSpec("alarm_word1", "DB10,WORD64", "alarm_bits")))
    func = _normalize(m)
    assert 'const ALARM_TAGS = [{"name": "alarms_general", "db": 10, "offset": 0}, {"name": "alarm_word1", "db": 10, "offset": 64}];' in func
    assert "if (ALARM_TAGS.some((a) => a.name === k)) continue;" in func
    assert "if (alarms) out[0].payload.alarms = alarms;" in func


LREAL_MACHINE = MachineSpec(
    code="olma-2", name="Olma 2", edge="edge-01", host="10.0.0.6", port=102, rack=0, slot=1, poll_ms=1000,
    tags=(TagSpec("total_count", "DB300,LREAL16", "total_count"),
          TagSpec("hurda", "DB300,LREAL24", "scrap_count"),
          TagSpec("basinc", "DB300,LREAL32", "process"),
          TagSpec("running", "DB300,X0.0", "running")),
)


def test_lreal_is_read_as_byte_array():
    nodes = build_managed_flows([line(1, LREAL_MACHINE)], "edge-01")
    vartable = {v["name"]: v["addr"] for v in by_type(nodes, "s7 endpoint")[0]["vartable"]}
    # node-red-contrib-s7'de LREAL yok: aynı 8 bayt BYTE dizisi olarak okunur; diğer tipler değişmez
    assert vartable == {"total_count": "DB300,BYTE16.8", "hurda": "DB300,BYTE24.8", "basinc": "DB300,BYTE32.8",
                        "running": "DB300,X0.0"}


def test_lreal_decoded_in_normalize_and_counters_rounded():
    func = _normalize(LREAL_MACHINE)
    assert ('const LREAL_TAGS = [{"name": "total_count", "round": true}, {"name": "hurda", "round": true}, '
            '{"name": "basinc", "round": false}];') in func
    assert "getFloat64(0, false)" in func            # Siemens: big-endian
    assert "msg.payload = payload;" in func
    # Çözme, tag filtresinden önce çalışır (dizi değerler filtrede atılırdı)
    assert func.index("LREAL_TAGS") < func.index("const tags = {};")


def test_machines_without_lreal_keep_identical_flow():
    plain = _normalize(machine("cnc-01"))
    assert "LREAL" not in plain and "const payload" not in plain
