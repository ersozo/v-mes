"""Ortam değişkenlerinden okunan ayarlar."""

from __future__ import annotations

import logging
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
    # Takılan bir sorgu API'nin iş parçacığını süresiz tutmasın (hepsi tükenirse API bütünüyle yanıt vermez):
    # lock_timeout_seconds: kilit beklemesinin sınırı (SQL Server SET LOCK_TIMEOUT; bağlantıya özel; 0 = sınırsız).
    # query_timeout_seconds: istemci tarafı sorgu zaman aşımı (FreeTDS; SÜREÇ GENELİ, bağlantıya özel verilemez;
    #   kopmuş bağlantı için emniyet ağı; bakım işlerini de kapsadığı için uzun tutulur; 0 = sınırsız).
    lock_timeout_seconds: int = 30
    query_timeout_seconds: int = 600

    @classmethod
    def from_env(cls) -> DbSettings:
        lock_timeout = int(_env("DB_LOCK_TIMEOUT_SECONDS", "30"))
        query_timeout = int(_env("DB_QUERY_TIMEOUT_SECONDS", "600"))
        if lock_timeout < 0 or query_timeout < 0:
            raise RuntimeError("DB_LOCK_TIMEOUT_SECONDS ve DB_QUERY_TIMEOUT_SECONDS 0 (sınırsız) veya pozitif olmalı")
        return cls(
            host=_env("MSSQL_HOST", "localhost"),
            port=int(_env("MSSQL_PORT", "1433")),
            database=_env("MSSQL_DB", "MES_DB"),
            user=_env("MSSQL_APP_USER"),
            password=_env("MSSQL_APP_PASSWORD"),
            lock_timeout_seconds=lock_timeout,
            query_timeout_seconds=query_timeout,
        )


EDGE_KINDS = ("hubbox", "local")


def local_nodered_url() -> str:
    """Yerel edge'in (sunucudaki compose Node-RED'i) Admin API adresi."""
    return (os.environ.get("LOCAL_NODERED_URL") or "http://nodered:1880").rstrip("/")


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
    def for_edge(cls, kind: str, url: str) -> NodeRedSettings:
        """Adres veritabanından; kimlik bilgileri edge türüne göre .env'den (veritabanına yazılmaz).

        local  → compose Node-RED'inin NODERED_ADMIN_USER / NODERED_ADMIN_PASSWORD bilgileri
        hubbox → tüm HUBBOX'lar için ortak EDGE_NODERED_USER / EDGE_NODERED_PASSWORD (+ EDGE_NODERED_TLS_VERIFY)
        """
        if kind == "local":
            return cls(
                url=url.rstrip("/"),
                user=os.environ.get("NODERED_ADMIN_USER") or None,
                password=os.environ.get("NODERED_ADMIN_PASSWORD") or None,
            )
        return cls(
            url=url.rstrip("/"),
            user=os.environ.get("EDGE_NODERED_USER") or None,
            password=os.environ.get("EDGE_NODERED_PASSWORD") or None,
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


def flow_mqtt_options(kind: str):
    """Üretilen akışlardaki edge → broker bağlantısı; edge türünden gelir.

    local  → env: host/kullanıcı/şifre compose Node-RED'inin ortam değişkenlerinden (${MQTT_HOST} = emqx),
             Docker iç ağında 1883, TLS yok.
    hubbox → inline: FLOW_MQTT_HOST, FLOW_MQTT_USER, FLOW_MQTT_PASSWORD, FLOW_MQTT_CA_FILE (edge'deki CA yolu)
             akışa yazılır. FLOW_MQTT_TLS=true → varsayılan port 8883.
    Ayar eksikse ValueError verir; yalnızca o edge'in planı/kontrolü hata gösterir.
    """
    from mes_api.flows.generator import MqttOptions

    if kind == "local":
        return MqttOptions(mode="env", tls=False, port=1883)
    # compose, tanımsız değişkenleri boş metin olarak geçirir → boş = tanımsız
    tls = (os.environ.get("FLOW_MQTT_TLS") or "false").lower() == "true"
    return MqttOptions(
        tls=tls,
        port=int(os.environ.get("FLOW_MQTT_PORT") or ("8883" if tls else "1883")),
        mode="inline",
        host=os.environ.get("FLOW_MQTT_HOST") or None,
        user=os.environ.get("FLOW_MQTT_USER") or None,
        password=os.environ.get("FLOW_MQTT_PASSWORD") or None,
        ca_file=os.environ.get("FLOW_MQTT_CA_FILE") or None,
        secret=os.environ.get("JWT_SECRET") or None,
    )


def warn_deprecated() -> None:
    """Aşama 9'da kaldırılan ayarlar .env'de kaldıysa uyarır (davranışı değiştirmez)."""
    if os.environ.get("FLOW_MQTT_MODE"):
        logging.getLogger("mes_api").warning(
            "FLOW_MQTT_MODE artık kullanılmıyor ve yok sayılıyor: MQTT modu edge türünden gelir (HUBBOX → inline, yerel → env)")
