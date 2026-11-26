"""Node-RED Admin API istemcisi — adminAuth açık ve kapalı Node-RED'ler (sahte HTTP)."""

import httpx
import pytest

from mes_api.flows.nodered import NodeRedAdmin, NodeRedError
from mes_api.settings import NodeRedSettings


def client(handler, user=None, password=None):
    s = NodeRedSettings(url="http://edge:1880", user=user, password=password)
    return NodeRedAdmin(s, httpx.Client(base_url=s.url, transport=httpx.MockTransport(handler)))


def test_no_auth_node_red_works_without_credentials():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path, req.headers.get("authorization")))
        if req.url.path == "/auth/login":
            return httpx.Response(200, json={})            # adminAuth kapalı
        if req.url.path == "/flows":
            return httpx.Response(200, json={"flows": [], "rev": "r1"})
        return httpx.Response(404)

    flows, rev = client(handler).get_flows()
    assert (flows, rev) == ([], "r1")
    assert ("GET", "/flows", None) in seen and not any(p == "/auth/token" for _, p, _ in seen)


def test_auth_node_red_uses_token():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/auth/login":
            return httpx.Response(200, json={"type": "credentials", "prompts": []})
        if req.url.path == "/auth/token":
            assert b"username=hubbox" in req.content
            return httpx.Response(200, json={"access_token": "tok"})
        if req.url.path == "/flows":
            assert req.headers["authorization"] == "Bearer tok"
            return httpx.Response(200, json={"flows": [], "rev": "r2"})
        return httpx.Response(404)

    assert client(handler, "hubbox", "hubbox").get_flows()[1] == "r2"


def test_auth_required_but_no_credentials_gives_clear_error():
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"type": "credentials"}) if req.url.path == "/auth/login" else httpx.Response(404)

    with pytest.raises(NodeRedError, match="EDGE_NODERED_USER"):
        client(handler).get_flows()


def test_tls_verify_defaults_on_and_can_be_disabled(monkeypatch):
    # HUBBOX'lar HTTPS'te üreticinin genel sertifikasını kullanır; doğrulama yalnızca açıkça kapatılınca kapanır
    for value, expected in [("", True), ("true", True), ("false", False), ("FALSE", False)]:
        monkeypatch.setenv("EDGE_NODERED_TLS_VERIFY", value)
        assert NodeRedSettings.for_edge("hubbox", "https://edge:1880").verify_tls is expected
    monkeypatch.delenv("EDGE_NODERED_TLS_VERIFY")
    assert NodeRedSettings.for_edge("hubbox", "https://edge:1880").verify_tls is True


def test_credentials_by_edge_kind(monkeypatch):
    # Yerel edge compose Node-RED'inin bilgilerini, HUBBOX'lar ortak HUBBOX bilgilerini kullanır; birbirine düşmez
    for k, v in {"NODERED_ADMIN_USER": "admin", "NODERED_ADMIN_PASSWORD": "yerel", "EDGE_NODERED_USER": "hubbox",
                 "EDGE_NODERED_PASSWORD": "saha", "EDGE_NODERED_TLS_VERIFY": "false"}.items():
        monkeypatch.setenv(k, v)
    local = NodeRedSettings.for_edge("local", "http://nodered:1880/")
    hub = NodeRedSettings.for_edge("hubbox", "https://10.146.168.19:1880")
    assert (local.url, local.user, local.password, local.verify_tls) == ("http://nodered:1880", "admin", "yerel", True)
    assert (hub.user, hub.password, hub.verify_tls) == ("hubbox", "saha", False)
    monkeypatch.setenv("EDGE_NODERED_USER", "")
    monkeypatch.setenv("EDGE_NODERED_PASSWORD", "")
    assert NodeRedSettings.for_edge("hubbox", "https://x:1880").user is None, "HUBBOX'a yerel edge şifresi gönderilmemeli"
