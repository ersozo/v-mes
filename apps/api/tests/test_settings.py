import logging

import pytest

from mes_api.settings import flow_mqtt_options, warn_deprecated

KEYS = ["FLOW_MQTT_MODE", "FLOW_MQTT_HOST", "FLOW_MQTT_PORT", "FLOW_MQTT_USER", "FLOW_MQTT_PASSWORD", "FLOW_MQTT_CA_FILE", "FLOW_MQTT_TLS"]
HUBBOX = {"FLOW_MQTT_HOST": "10.146.0.50", "FLOW_MQTT_USER": "nodered", "FLOW_MQTT_PASSWORD": "x",
          "FLOW_MQTT_PORT": "", "FLOW_MQTT_TLS": "true", "FLOW_MQTT_CA_FILE": "/data/ca.crt"}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    # docker compose, ${X:-} ile tanımsız değişkenleri boş metin olarak geçirir
    for k in KEYS:
        monkeypatch.setenv(k, "")


def test_local_edge_uses_node_red_env_without_tls(monkeypatch):
    # Sunucudaki Node-RED broker'a Docker iç ağında bağlanır; HUBBOX'lar için açılan TLS ona uygulanmaz
    for k, v in HUBBOX.items():
        monkeypatch.setenv(k, v)
    o = flow_mqtt_options("local")
    assert (o.mode, o.port, o.tls, o.host) == ("env", 1883, False, None)


def test_hubbox_is_inline_from_env(monkeypatch):
    for k, v in HUBBOX.items():
        monkeypatch.setenv(k, v)
    o = flow_mqtt_options("hubbox")
    assert (o.mode, o.host, o.port, o.tls, o.ca_file) == ("inline", "10.146.0.50", 8883, True, "/data/ca.crt")


def test_hubbox_without_tls_defaults_to_1883(monkeypatch):
    for k, v in {**HUBBOX, "FLOW_MQTT_TLS": "", "FLOW_MQTT_CA_FILE": ""}.items():
        monkeypatch.setenv(k, v)
    o = flow_mqtt_options("hubbox")
    assert (o.mode, o.port, o.tls) == ("inline", 1883, False)


def test_hubbox_missing_values_fail_fast():
    with pytest.raises(ValueError, match="FLOW_MQTT_HOST"):
        flow_mqtt_options("hubbox")
    # yerel edge'in HUBBOX ayarına ihtiyacı yok
    assert flow_mqtt_options("local").mode == "env"


def test_flow_mqtt_mode_is_ignored_with_warning(monkeypatch, caplog):
    monkeypatch.setenv("FLOW_MQTT_MODE", "env")
    for k, v in HUBBOX.items():
        monkeypatch.setenv(k, v)
    assert flow_mqtt_options("hubbox").mode == "inline"
    with caplog.at_level(logging.WARNING, logger="mes_api"):
        warn_deprecated()
    assert "FLOW_MQTT_MODE" in caplog.text
