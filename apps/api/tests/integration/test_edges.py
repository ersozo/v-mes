"""Çoklu edge: makine başına HUBBOX, sunucudaki yerel edge (karma), edge başına bağımsız dağıtım."""

import pytest

from conftest import default_site_id, make_line_and_machine, unique
from mes_api.flows import service

TAGS = [{"name": "total_count", "address": "DB200,WORD966", "role": "total_count"}]


class FakeNR:
    """URL'e göre ayrı Node-RED'ler; 'down' içeren adres erişilemez."""

    stores: dict[str, dict] = {}

    def __init__(self, url):
        self.url = url
        FakeNR.stores.setdefault(url, {"flows": [], "rev": "r0"})

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_flows(self):
        if "down" in self.url:
            raise ConnectionError("bağlantı reddedildi")
        st = FakeNR.stores[self.url]
        return [{k: v for k, v in n.items() if k != "credentials"} for n in st["flows"]], st["rev"]

    def deploy_flows(self, flows, rev):
        st = FakeNR.stores[self.url]
        st["flows"], st["rev"] = flows, rev + "+"
        return st["rev"]


HUBBOX_MQTT = {"FLOW_MQTT_HOST": "10.3.65.98", "FLOW_MQTT_USER": "nodered", "FLOW_MQTT_PASSWORD": "x",
               "FLOW_MQTT_PORT": "", "FLOW_MQTT_TLS": "true", "FLOW_MQTT_CA_FILE": "/data/certs/ca.crt"}


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeNR.stores = {}
    monkeypatch.setattr(service, "_admin", lambda edge: FakeNR(edge.nodered_url))
    for k, v in HUBBOX_MQTT.items():
        monkeypatch.setenv(k, v)


def local_edge(client, admin) -> dict:
    """Geliştirme seed'indeki edge-01 sunucudaki Node-RED'dir (V008 → local)."""
    return next(e for e in client.get("/api/edges", headers=admin).json() if e["kind"] == "local")


def broker(flows: list[dict]) -> dict:
    return next(n for n in flows if n["type"] == "mqtt-broker")


def edge(client, admin, url):
    r = client.post("/api/edges", headers=admin, json={"code": unique("hubbox"), "name": "HUBBOX", "nodered_url": url})
    assert r.status_code == 201, r.text
    return r.json()


def test_edge_crud_and_validation(client, admin, users):
    e = edge(client, admin, "http://10.146.168.19:1880")
    assert e["machine_count"] == 0
    assert client.post("/api/edges", headers=users["operator"], json={"code": "x", "name": "x", "nodered_url": "http://x:1880"}).status_code == 403
    assert client.post("/api/edges", headers=admin, json={"code": "Bad Code", "name": "x", "nodered_url": "http://x:1880"}).status_code == 422
    assert client.post("/api/edges", headers=admin, json={"code": unique("e"), "name": "x", "nodered_url": "ftp://x"}).status_code == 422
    assert client.patch(f"/api/edges/{e['id']}", headers=admin, json={"code": "yeni"}).json()["code"] == e["code"]  # kod değişmez
    assert client.patch(f"/api/edges/{e['id']}", headers=admin, json={"nodered_url": "http://10.146.168.20:1880"}).json()["nodered_url"].endswith(".20:1880")


def test_machine_edge_assignment_and_independent_deploys(client, admin):
    e1 = edge(client, admin, "http://hubbox-a:1880")
    e2 = edge(client, admin, "http://hubbox-down:1880")
    m1 = make_line_and_machine(client, admin, state_source="counter", plc={"host": "192.168.10.1", "edge_id": e1["id"], "tags": TAGS})
    line_id = m1["line_id"]
    m2 = client.post("/api/machines", headers=admin, json={"line_id": line_id, "code": unique("m"), "name": "İkinci", "state_source": "counter",
                                                            "plc": {"host": "192.168.10.1", "edge_id": e2["id"], "tags": TAGS}}).json()
    assert m1["plc"]["edge_code"] == e1["code"] and m2["plc"]["edge_code"] == e2["code"]
    assert {x["code"]: x["machine_count"] for x in client.get("/api/edges", headers=admin).json()}[e1["code"]] == 1

    p = client.get(f"/api/flows/preview", headers=admin).json()
    by_code = {x["code"]: x for x in p["edges"]}
    assert by_code[e1["code"]]["diff"]["has_changes"] and by_code[e1["code"]]["machine_count"] == 1
    assert by_code[e2["code"]]["error"] and e2["code"] in p["unreachable"]

    # Erişilemeyen edge diğerinin dağıtımını engellemez
    results = {r["code"]: r for r in client.post("/api/flows/deploy", headers=admin).json()["results"]}
    assert results[e1["code"]]["status"] == "deployed"
    assert results[e2["code"]]["status"] == "failed"
    deployed = FakeNR.stores["http://hubbox-a:1880"]["flows"]
    endpoints = [n for n in deployed if n["type"] == "s7 endpoint"]
    assert [n["name"].split(" @")[0] for n in endpoints] == [m1["code"]], "edge yalnızca kendi makinesini almalı"

    # Tek edge dağıtımı
    only = client.post(f"/api/flows/deploy?edge_id={e1['id']}", headers=admin).json()["results"]
    assert [r["code"] for r in only] == [e1["code"]] and only[0]["status"] == "unchanged"

    # Makine atanmış edge silinemez
    assert client.delete(f"/api/edges/{e1['id']}", headers=admin).status_code == 409


def test_edge_required_when_multiple_edges(client, admin):
    edge(client, admin, "http://hubbox-b:1880")
    area = client.post("/api/areas", headers=admin, json={"site_id": default_site_id(client, admin), "slug": unique("a"), "name": "A"}).json()
    line = client.post("/api/lines", headers=admin, json={"area_id": area["id"], "slug": "h", "name": "H"}).json()
    r = client.post("/api/machines", headers=admin, json={"line_id": line["id"], "code": unique("m"), "name": "x", "state_source": "counter",
                                                           "plc": {"host": "192.168.10.1", "tags": TAGS}})
    assert r.status_code == 422 and "edge" in r.text


def test_edge_kinds_validation(client, admin):
    local = local_edge(client, admin)
    assert local["code"] == "edge-01" and local["nodered_url"] == "http://nodered:1880"
    # Kurulumda tek yerel edge
    r = client.post("/api/edges", headers=admin, json={"code": unique("sunucu"), "name": "Sunucu", "kind": "local"})
    assert r.status_code == 409 and "yerel edge" in r.text
    # HUBBOX'ta adres zorunlu; tür değiştirilemez; yerel edge'in adresi sabit
    assert client.post("/api/edges", headers=admin, json={"code": unique("h"), "name": "H"}).status_code == 422
    assert client.post("/api/edges", headers=admin, json={"code": unique("h"), "name": "H", "kind": "x", "nodered_url": "http://a:1880"}).status_code == 422
    hub = edge(client, admin, "https://10.146.168.30:1880")
    assert hub["kind"] == "hubbox"
    assert client.patch(f"/api/edges/{hub['id']}", headers=admin, json={"kind": "local"}).json()["kind"] == "hubbox"
    assert client.patch(f"/api/edges/{local['id']}", headers=admin, json={"nodered_url": "http://baska:1880"}).status_code == 422
    assert client.patch(f"/api/edges/{local['id']}", headers=admin, json={"name": local["name"]}).status_code == 200


def test_hybrid_line_mqtt_by_kind_and_moving_a_machine(client, admin):
    """Aynı hatta biri HUBBOX'tan, biri doğrudan okunan iki makine; makine HUBBOX'tan yerel edge'e taşınır."""
    local = local_edge(client, admin)
    hub = edge(client, admin, "https://hubbox-eski:1880")
    old = make_line_and_machine(client, admin, plc={"host": "192.168.10.1", "edge_id": hub["id"], "tags": TAGS})
    new = client.post("/api/machines", headers=admin, json={"line_id": old["line_id"], "code": unique("m"), "name": "Yeni", "state_source": "counter",
                                                             "plc": {"host": "10.150.1.20", "edge_id": local["id"], "tags": TAGS}}).json()
    p = {e["code"]: e for e in client.get("/api/flows/preview?include_flows=true", headers=admin).json()["edges"]}
    tab = f"mes-line-{old['line_id']}"
    assert p[hub["code"]]["kind"] == "hubbox" and p[local["code"]]["kind"] == "local"
    hub_broker, local_broker = broker(p[hub["code"]]["flows"]), broker(p[local["code"]]["flows"])
    assert (hub_broker["broker"], hub_broker["port"], hub_broker["usetls"]) == ("10.3.65.98", "8883", True)
    assert (local_broker["broker"], local_broker["port"], local_broker["usetls"]) == ("${MQTT_HOST}", "1883", False)
    assert not any(n["type"] == "tls-config" for n in p[local["code"]]["flows"]), "yerel edge'e HUBBOX TLS'i uygulanmamalı"
    # Her edge'de hat sekmesi yalnızca o edge'in makinesini okur
    def hosts(code):
        return sorted(n["address"] for n in p[code]["flows"] if n["type"] == "s7 endpoint" and n.get("z") == tab)
    assert hosts(hub["code"]) == ["192.168.10.1"] and hosts(local["code"]) == ["10.150.1.20"]

    for code in (hub["code"], local["code"]):
        e_id = hub["id"] if code == hub["code"] else local["id"]
        assert client.post(f"/api/flows/deploy?edge_id={e_id}", headers=admin).json()["results"][0]["status"] == "deployed"
    assert tab in [n["id"] for n in FakeNR.stores["https://hubbox-eski:1880"]["flows"] if n["type"] == "tab"]

    # Eski makine yeni hatta doğrudan erişime alındı: önce yeni edge, sonra eski edge dağıtılır
    r = client.put(f"/api/machines/{old['id']}/plc", headers=admin, json={**old["plc"], "host": "10.150.1.21", "edge_id": local["id"]})
    assert r.status_code == 200, r.text
    to_local = client.post(f"/api/flows/deploy?edge_id={local['id']}", headers=admin).json()["results"][0]
    assert to_local["status"] == "deployed" and tab in to_local["diff"]["changed"]
    from_hub = client.post(f"/api/flows/deploy?edge_id={hub['id']}", headers=admin).json()["results"][0]
    assert from_hub["status"] == "deployed" and tab in from_hub["diff"]["removed"], "HUBBOX'ta hattın makinesi kalmadı → sekme silinir"
    assert not any(n["type"] == "s7 endpoint" for n in FakeNR.stores["https://hubbox-eski:1880"]["flows"])


def test_missing_hubbox_mqtt_only_fails_hubbox_edges(client, admin, monkeypatch):
    hub = edge(client, admin, "https://hubbox-ayarsiz:1880")
    make_line_and_machine(client, admin, plc={"host": "192.168.10.1", "edge_id": hub["id"], "tags": TAGS})
    monkeypatch.setenv("FLOW_MQTT_HOST", "")
    p = {e["code"]: e for e in client.get("/api/flows/preview", headers=admin).json()["edges"]}
    assert "FLOW_MQTT_HOST" in p[hub["code"]]["error"]
    assert p[local_edge(client, admin)["code"]]["error"] is None
    check = client.post(f"/api/edges/{hub['id']}/check", headers=admin).json()
    assert not check["ok"] and any("FLOW_MQTT_HOST" in i["text"] for i in check["items"])
