"""Geçici veritabanı hataları (bağlantı, kilit beklemesi, sorgu zaman aşımı) 500 yerine anlaşılır 503 döner."""

import pymssql
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mes_api import errors
from mes_api.settings import DbSettings

# Gerçek SQL Server 2022 + pymssql 2.4.4 ile görülen hatalar
LOCK = pymssql.OperationalError(1222, b"Lock request time out period exceeded.DB-Lib error message 20018, severity 16")
TIMEOUT = pymssql.OperationalError(20047, b"DB-Lib error message 20003, severity 6:\nTDS server connection timed out\n"
                                          b"DB-Lib error message 20047, severity 9:\nDBPROCESS is dead or not enabled\n")
DOWN = pymssql.OperationalError(20009, b"DB-Lib error message 20009, severity 9:\nUnable to connect: Adaptive Server is unavailable")


@pytest.mark.parametrize(("exc", "text"), [(LOCK, "başka bir işlem"), (TIMEOUT, "zaman aşımı"), (DOWN, "ulaşılamıyor")])
def test_operational_errors_become_503(exc, text):
    app = FastAPI()
    errors.install(app)

    @app.get("/x")
    def boom():
        raise exc

    r = TestClient(app).get("/x")
    assert r.status_code == 503
    assert text in r.json()["detail"]


def test_integrity_errors_unchanged():
    app = FastAPI()
    errors.install(app)

    @app.get("/x")
    def boom():
        raise pymssql.IntegrityError(2627, b"Violation of UNIQUE KEY constraint")

    assert TestClient(app).get("/x").status_code == 409


def _db_env(monkeypatch, **extra):
    monkeypatch.setenv("MSSQL_APP_USER", "u")
    monkeypatch.setenv("MSSQL_APP_PASSWORD", "p")
    for k in ("DB_LOCK_TIMEOUT_SECONDS", "DB_QUERY_TIMEOUT_SECONDS"):
        monkeypatch.delenv(k, raising=False)
    for k, v in extra.items():
        monkeypatch.setenv(k, v)


def test_db_timeouts_default(monkeypatch):
    _db_env(monkeypatch)
    s = DbSettings.from_env()
    assert (s.lock_timeout_seconds, s.query_timeout_seconds) == (30, 600)


def test_db_timeouts_from_env_and_zero_means_unlimited(monkeypatch):
    _db_env(monkeypatch, DB_LOCK_TIMEOUT_SECONDS="0", DB_QUERY_TIMEOUT_SECONDS="120")
    s = DbSettings.from_env()
    assert (s.lock_timeout_seconds, s.query_timeout_seconds) == (0, 120)


def test_db_timeouts_reject_negative(monkeypatch):
    _db_env(monkeypatch, DB_LOCK_TIMEOUT_SECONDS="-1")
    with pytest.raises(RuntimeError):
        DbSettings.from_env()
