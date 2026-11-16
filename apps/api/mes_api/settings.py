"""Ortam değişkenlerinden okunan ayarlar."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise RuntimeError(f"{name} ortam değişkeni gerekli")
    return value


@dataclass(frozen=True)
class DbSettings:
    host: str
    port: int
    database: str
    user: str
    password: str

    @classmethod
    def from_env(cls) -> DbSettings:
        return cls(
            host=_env("MSSQL_HOST", "localhost"),
            port=int(_env("MSSQL_PORT", "1433")),
            database=_env("MSSQL_DB", "MES_DB"),
            user=_env("MSSQL_APP_USER"),
            password=_env("MSSQL_APP_PASSWORD"),
        )


@dataclass(frozen=True)
class NodeRedSettings:
    """Edge'deki Node-RED Admin API'si. Node-RED'de adminAuth kapalıysa kullanıcı/şifre boş bırakılabilir."""

    url: str
    user: str | None
    password: str | None
    # HTTPS'te sertifika doğrulaması. HUBBOX'lar üreticinin genel, IP içermeyen sertifikasını kullanıyor ve
    # kurumsal firewall araya girebiliyor; bu yüzden sahada kapatılabilir (EDGE_NODERED_TLS_VERIFY=false).
    verify_tls: bool = True

    @classmethod
    def for_url(cls, url: str) -> NodeRedSettings:
        """Edge'in adresi veritabanından; kimlik bilgileri tüm edge'ler için ortak (NODERED_ADMIN_*)."""
        return cls(
            url=url.rstrip("/"),
            user=os.environ.get("NODERED_ADMIN_USER") or None,
            password=os.environ.get("NODERED_ADMIN_PASSWORD") or None,
            verify_tls=(os.environ.get("EDGE_NODERED_TLS_VERIFY") or "true").lower() != "false",
        )


@dataclass(frozen=True)
class AuthSettings:
    jwt_secret: str
    access_ttl_seconds: int
    refresh_ttl_seconds: int
    cookie_secure: bool

    @classmethod
    def from_env(cls) -> AuthSettings:
        secret = _env("JWT_SECRET")
        if len(secret) < 32:
            raise RuntimeError("JWT_SECRET en az 32 karakter olmalı")
        return cls(
            jwt_secret=secret,
            access_ttl_seconds=int(_env("ACCESS_TOKEN_TTL_SECONDS", "900")),
            refresh_ttl_seconds=int(_env("REFRESH_TOKEN_TTL_SECONDS", str(7 * 24 * 3600))),
            cookie_secure=_env("COOKIE_SECURE", "false").lower() == "true",
        )


def flow_mqtt_options():
    """Üretilen akışlardaki edge → broker bağlantısı.

    FLOW_MQTT_MODE=env (varsayılan; compose'daki Node-RED) veya inline (HUBBOX gibi harici edge):
      FLOW_MQTT_HOST, FLOW_MQTT_USER, FLOW_MQTT_PASSWORD, FLOW_MQTT_CA_FILE (TLS'de edge'deki CA yolu)
    FLOW_MQTT_TLS=true → varsayılan port 8883.
    """
    from mes_api.flows.generator import MqttOptions

    # compose, tanımsız değişkenleri boş metin olarak geçirir → boş = tanımsız
    tls = (os.environ.get("FLOW_MQTT_TLS") or "false").lower() == "true"
    return MqttOptions(
        tls=tls,
        port=int(os.environ.get("FLOW_MQTT_PORT") or ("8883" if tls else "1883")),
        mode=(os.environ.get("FLOW_MQTT_MODE") or "env").lower(),
        host=os.environ.get("FLOW_MQTT_HOST") or None,
        user=os.environ.get("FLOW_MQTT_USER") or None,
        password=os.environ.get("FLOW_MQTT_PASSWORD") or None,
        ca_file=os.environ.get("FLOW_MQTT_CA_FILE") or None,
        secret=os.environ.get("JWT_SECRET") or None,
    )
