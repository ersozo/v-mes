"""POST /api/plc/test — Node-RED sahte istemciyle (geliştirme Node-RED'ine dokunulmaz)."""

import json

import pytest

from conftest import default_edge_id
from mes_api.routers import plc_tools

BODY = {"host": "10.150.1.20", "port": 102, "rack": 0, "slot": 1, "poll_ms": 1000,
        "tags": [{"name": "total_count", "address": "db200,word956", "role": "total_count"}]}


class FakeAdmin:
    seen: dict = {}
    reachable = True

    def __init__(self, settings):
        FakeAdmin.seen["settings"] = settings
        self.flows, self.rev = [], 0

    def __enter__(self):
        if not FakeAdmin.reachable:
            raise ConnectionError("bağlantı reddedildi")
        return self

    def __exit__(self, *exc):
        return False

    def get_flows(self):
        return list(self.flows), str(self.rev)

    def deploy_flows(self, flows, rev):
        self.flows, self.rev = flows, self.rev + 1
        FakeAdmin.seen.setdefault("deploys", []).append(flows)
        return str(self.rev)

    def get_flow_context(self, tab):
        return {"values": {"msg": json.dumps({"total_count": 42}), "format": "Object"}, "status": {"msg": "green:online", "format": "string[12]"}}


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeAdmin.seen, FakeAdmin.reachable = {}, True
    monkeypatch.setattr(plc_tools, "NodeRedAdmin", FakeAdmin)
    monkeypatch.setattr(plc_tools.plc_test, "POLL_SECONDS", 0.01)


def test_connection_test_with_unsaved_config(client, admin):
    r = client.post("/api/plc/test", headers=admin, json={**BODY, "edge_id": default_edge_id(client, admin)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["tags"] == [{"name": "total_count", "address": "DB200,WORD956", "value": 42, "read": True}]
    # yerel edge (edge-01) kendi Node-RED kimliğiyle; test sekmesi gerçek adresle kuruldu ve kaldırıldı
    assert FakeAdmin.seen["settings"].url == "http://nodered:1880"
    ep = next(n for n in FakeAdmin.seen["deploys"][0] if n["type"] == "s7 endpoint")
    assert ep["address"] == "10.150.1.20" and ep["vartable"] == [{"addr": "DB200,WORD956", "name": "total_count"}]
    assert FakeAdmin.seen["deploys"][-1] == []


def test_connection_test_errors(client, admin, users):
    edge_id = default_edge_id(client, admin)
    assert client.post("/api/plc/test", headers=users["operator"], json={**BODY, "edge_id": edge_id}).status_code == 403
    assert client.post("/api/plc/test", headers=admin, json=BODY).status_code == 422          # edge seçilmedi
    assert client.post("/api/plc/test", headers=admin, json={**BODY, "edge_id": 999999}).status_code == 422
    assert client.post("/api/plc/test", headers=admin, json={**BODY, "edge_id": edge_id, "host": "10.1.1.1:102"}).status_code == 422
    FakeAdmin.reachable = False
    r = client.post("/api/plc/test", headers=admin, json={**BODY, "edge_id": edge_id})
    assert r.status_code == 502 and "edge-01" in r.json()["detail"]
