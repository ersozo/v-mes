"""Node-RED Admin API istemcisi."""

from __future__ import annotations

import httpx

from mes_api.settings import NodeRedSettings


class NodeRedError(RuntimeError):
    pass


class FlowConflictError(NodeRedError):
    """Akış, okunduktan sonra başka biri tarafından değiştirildi (rev uyuşmazlığı)."""


# Deploy, değişen sekmeleri durdurmayı bekler. Bağlanmaya çalışan bir S7 düğümü Node-RED'in kapanma
# zaman aşımı (15 sn) dolana kadar kapanmaz; istemci bundan uzun beklemeli (sahada ve testte görüldü).
DEPLOY_TIMEOUT_SECONDS = 60


class NodeRedAdmin:
    def __init__(self, settings: NodeRedSettings, client: httpx.Client | None = None) -> None:
        self._s = settings
        self._client = client or httpx.Client(base_url=settings.url, timeout=15, verify=settings.verify_tls)
        self._token: str | None = None
        self._auth: bool | None = None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> NodeRedAdmin:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def auth_required(self) -> bool:
        """Node-RED'de adminAuth açık mı? (GET /auth/login boş nesne dönüyorsa kapalıdır)"""
        r = self._client.get("/auth/login")
        if r.status_code != 200:
            raise NodeRedError(f"Node-RED'e ulaşılamadı veya beklenmeyen yanıt (HTTP {r.status_code})")
        return bool(r.json().get("type"))

    def _auth_headers(self) -> dict[str, str]:
        if self._auth is None:
            self._auth = self.auth_required()
        if not self._auth:
            return {}
        if not self._s.user or not self._s.password:
            raise NodeRedError("Node-RED kimlik doğrulama istiyor; .env'de tanımlayın: HUBBOX için EDGE_NODERED_USER / EDGE_NODERED_PASSWORD, "
                                  "yerel edge için NODERED_ADMIN_USER / NODERED_ADMIN_PASSWORD")
        if self._token is None:
            r = self._client.post(
                "/auth/token",
                data={
                    "client_id": "node-red-admin",
                    "grant_type": "password",
                    "scope": "*",
                    "username": self._s.user,
                    "password": self._s.password,
                },
            )
            if r.status_code != 200:
                raise NodeRedError(f"Node-RED kimlik doğrulaması başarısız (HTTP {r.status_code})")
            self._token = r.json()["access_token"]
        return {"Authorization": f"Bearer {self._token}"}

    def get_flows(self) -> tuple[list[dict], str]:
        """Etkin akışları ve revizyon kimliğini döner."""
        r = self._client.get("/flows", headers={**self._auth_headers(), "Node-RED-API-Version": "v2"})
        if r.status_code != 200:
            raise NodeRedError(f"Akışlar okunamadı (HTTP {r.status_code}): {r.text[:200]}")
        body = r.json()
        return body["flows"], body["rev"]

    def deploy_flows(self, flows: list[dict], rev: str) -> str:
        """Yalnızca değişen akışları yeniden başlatarak deploy eder; yeni rev'i döner."""
        r = self._client.post(
            "/flows",
            json={"flows": flows, "rev": rev},
            headers={
                **self._auth_headers(),
                "Node-RED-API-Version": "v2",
                "Node-RED-Deployment-Type": "flows",
            },
            timeout=DEPLOY_TIMEOUT_SECONDS,
        )
        if r.status_code == 409:
            raise FlowConflictError("Node-RED akışı bu sırada değiştirildi; önizlemeyi yenileyip tekrar deneyin")
        if r.status_code != 200:
            raise NodeRedError(f"Deploy başarısız (HTTP {r.status_code}): {r.text[:500]}")
        return r.json()["rev"]

    def get_settings(self) -> dict:
        r = self._client.get("/settings", headers=self._auth_headers())
        if r.status_code != 200:
            raise NodeRedError(f"Ayarlar okunamadı (HTTP {r.status_code})")
        return r.json()

    def get_nodes(self) -> list[dict]:
        r = self._client.get("/nodes", headers={**self._auth_headers(), "Accept": "application/json"})
        if r.status_code != 200:
            raise NodeRedError(f"Yüklü düğümler okunamadı (HTTP {r.status_code})")
        return r.json()

    def get_flow_context(self, flow_id: str) -> dict:
        """Bir sekmenin flow context'i (bellek deposu): {anahtar: {"msg": <kodlanmış değer>, "format": ...}}."""
        r = self._client.get(f"/context/flow/{flow_id}", headers=self._auth_headers())
        if r.status_code == 404:
            return {}
        if r.status_code != 200:
            raise NodeRedError(f"Akış context'i okunamadı (HTTP {r.status_code})")
        body = r.json()
        # Birden çok context deposu tanımlıysa yanıt depo adına göre gruplanır; varsayılan "memory"
        return body.get("memory", body) if isinstance(body, dict) else {}
