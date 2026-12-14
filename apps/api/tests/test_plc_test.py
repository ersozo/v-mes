"""PLC bağlantı testi: geçici sekme, context okuma, temizlik ve hata teşhisi (sahte Node-RED ile)."""

import json

import pytest

from mes_api.flows import plc_test
from mes_api.flows.generator import MachineSpec, TagSpec, diff_managed
from mes_api.flows.nodered import FlowConflictError

MACHINE = MachineSpec(code="test", name="test", edge="sunucu", host="10.150.1.20", port=102, rack=0, slot=1, poll_ms=1000,
                      tags=(TagSpec("total_count", "DB200,WORD956"), TagSpec("running", "DB200,X952.2")))
USER_TAB = [{"id": "user", "type": "tab", "label": "Kullanıcı"}, {"id": "n1", "type": "inject", "z": "user"}]


def ctx(**values):
    """Admin API'nin flow context biçimi."""
    out = {}
    for k, v in values.items():
        out[k] = {"msg": v, "format": f"string[{len(v)}]"} if isinstance(v, str) else {"msg": json.dumps(v), "format": "Object"}
    return out


class FakeNR:
    def __init__(self, contexts, conflicts=0, flows=None):
        self.flows = list(flows if flows is not None else USER_TAB)
        self.rev = 1
        self.contexts = list(contexts)   # her okumada sıradaki (sonuncusu tekrarlanır)
        self.conflicts = conflicts
        self.deploys: list[list[dict]] = []

    def get_flows(self):
        return [dict(n) for n in self.flows], str(self.rev)

    def deploy_flows(self, flows, rev):
        if self.conflicts:
            self.conflicts -= 1
            self.rev += 1
            raise FlowConflictError("çakışma")
        assert rev == str(self.rev)
        self.flows, self.rev = flows, self.rev + 1
        self.deploys.append(flows)
        return str(self.rev)

    def get_flow_context(self, tab):
        assert any(n["id"] == tab for n in self.flows), "context, dağıtılmış test sekmesinden okunmalı"
        return self.contexts.pop(0) if len(self.contexts) > 1 else self.contexts[0]


class Clock:
    def __init__(self):
        self.t = 0.0

    def sleep(self, s):
        self.t += s

    def mono(self):
        return self.t


def run(nr, **kw):
    c = Clock()
    return plc_test.run_test(nr, "sunucu", MACHINE, sleep=c.sleep, clock=c.mono, now=lambda: 1_800_000_000 + c.t, **kw)


def test_success_reads_values_and_removes_tab():
    nr = FakeNR([ctx(status="yellow:connecting"), ctx(status="green:online", values={"total_count": 812, "running": True})])
    r = run(nr)
    assert r["ok"] and r["connected"] and r["diagnosis"] is None and r["cleanup_error"] is None
    assert [(t["name"], t["value"], t["read"]) for t in r["tags"]] == [("total_count", 812, True), ("running", True, True)]
    test_tab = [n for n in nr.deploys[0] if n["type"] == "tab" and n["id"].startswith("mes-test-")]
    assert len(test_tab) == 1
    assert nr.flows == USER_TAB, "test bitince yalnızca kullanıcının akışı kalmalı"
    assert r["duration_ms"] < 2000


def test_test_tab_reuses_endpoint_settings_with_short_cycle():
    nodes = plc_test.build_test_flow("mes-test-1-abc", MACHINE)
    ep = next(n for n in nodes if n["type"] == "s7 endpoint")
    assert (ep["address"], ep["port"], ep["rack"], ep["slot"], ep["cycletime"]) == ("10.150.1.20", "102", "0", "1", "500")
    assert ep["vartable"] == [{"addr": "DB200,WORD956", "name": "total_count"}, {"addr": "DB200,X952.2", "name": "running"}]
    assert all(n["id"] == "mes-test-1-abc" or n["z"] == "mes-test-1-abc" for n in nodes)
    assert not any(n["type"] in ("mqtt out", "mqtt-broker") for n in nodes), "test hiçbir şey yayınlamamalı"


def test_unreachable_waits_then_diagnoses():
    nr = FakeNR([ctx(status="yellow:connecting")])
    r = run(nr)
    assert not r["ok"] and not r["connected"] and r["diagnosis"]["code"] == "unreachable"
    assert "TCP 102" in r["diagnosis"]["message"]
    assert r["duration_ms"] >= plc_test.WAIT_SECONDS * 1000 - 1
    assert nr.flows == USER_TAB


def test_connect_timeout_error_is_unreachable():
    nr = FakeNR([ctx(status="red:offline", errors=["Error: Timeout connecting to the transport"])])
    assert run(nr)["diagnosis"]["code"] == "unreachable"


def test_invalid_address_names_the_tag_and_stops_early():
    err = 'Error: Error returned from request of Area [132] DB [200] Addr [956] Len [2]: "Invalid address"'
    nr = FakeNR([ctx(status="red:offline", errors=[err])])
    r = run(nr)
    assert r["diagnosis"]["code"] == "address" and "total_count" in r["diagnosis"]["message"] and "Optimized" in r["diagnosis"]["message"]
    assert r["duration_ms"] < plc_test.WAIT_SECONDS * 1000, "kesin hata için tüm süre beklenmemeli"


@pytest.mark.parametrize("message, code", [
    ('Error returned from request of Area [132] DB [200] Addr [0] Len [2]: "Accessing the object not allowed"', "putget"),
    ("Error: Function not available", "putget"),
    ('Error returned from request of Area [132] DB [5] Addr [0] Len [2]: "Object does not exist"', "address"),
    ('Error returned ... "Data type not supported"', "type"),
    ("Error: connect ECONNREFUSED 10.150.1.20:102", "refused"),
    ("Error: connect EHOSTUNREACH 10.150.1.20:102", "no_route"),
    ("Error: Request timeout", "timeout"),
    ("Error: bambaşka bir şey", "unknown"),
])
def test_diagnosis_codes(message, code):
    assert plc_test.diagnose([message], "red:offline", False, MACHINE.tags)[0] == code


def test_retries_on_conflict_and_cleans_stale_test_tabs():
    stale = [{"id": "mes-test-1700000000-aaaaaa", "type": "tab"}, {"id": "x", "type": "s7 endpoint", "z": "mes-test-1700000000-aaaaaa"}]
    fresh = [{"id": "mes-test-1800000000-bbbbbb", "type": "tab"}]   # başka bir test şu an çalışıyor olabilir
    nr = FakeNR([ctx(values={"total_count": 1, "running": False})], conflicts=1, flows=USER_TAB + stale + fresh)
    r = run(nr)
    assert r["ok"]
    assert nr.flows == USER_TAB + fresh


def test_cleanup_failure_is_reported_not_raised():
    nr = FakeNR([ctx(values={"total_count": 1, "running": False})])
    original = nr.deploy_flows
    calls = {"n": 0}

    def flaky(flows, rev):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("Node-RED yanıt vermedi")
        return original(flows, rev)

    nr.deploy_flows = flaky
    r = run(nr)
    assert r["ok"] and "yanıt vermedi" in r["cleanup_error"]


def test_regular_deploy_removes_leftover_test_tab():
    """Yarıda kalan test sekmesi yönetilen (mes-) bir sekmedir: normal dağıtım onu siler."""
    leftover = plc_test.build_test_flow("mes-test-1-abc", MACHINE)
    assert "mes-test-1-abc" in diff_managed(USER_TAB + leftover, []).removed_tabs


def test_test_flow_decodes_lreal_like_the_normal_flow():
    m = MachineSpec(**{**MACHINE.__dict__, "tags": (TagSpec("total_count", "DB300,LREAL16", "total_count"),)})
    nodes = plc_test.build_test_flow("mes-test-1-abc", m)
    ep = next(n for n in nodes if n["type"] == "s7 endpoint")
    assert ep["vartable"] == [{"addr": "DB300,BYTE16.8", "name": "total_count"}]
    store = next(n for n in nodes if n.get("name") == "değerler")["func"]
    assert 'const LREAL_TAGS = [{"name": "total_count", "round": true}];' in store
    assert store.endswith("flow.set('values', msg.payload);\nreturn null;")
    plain = next(n for n in plc_test.build_test_flow("mes-test-1-abc", MACHINE) if n.get("name") == "değerler")["func"]
    assert plain == "flow.set('values', msg.payload);\nreturn null;"
