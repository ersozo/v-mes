"""Veritabanı kısıtlama ihlallerini ve geçici veritabanı hatalarını anlaşılır HTTP hatalarına çevirir."""

from __future__ import annotations

import logging

import pymssql
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = logging.getLogger("mes_api")


def _message(exc: pymssql.IntegrityError) -> tuple[int, str]:
    code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
    text = str(exc.args[1] if len(exc.args) > 1 else exc)
    if code in (2627, 2601):
        return 409, "Bu değere sahip bir kayıt zaten var"
    if code == 547 and "REFERENCE" in text:
        if "DELETE" in text:
            return 409, "Bu kayda bağlı başka kayıtlar olduğu için silinemiyor"
        return 422, "Başvurulan kayıt bulunamadı"
    if code == 547:
        return 422, "Değer, izin verilen aralığın veya kuralların dışında"
    return 409, "Veritabanı kısıtlaması ihlal edildi"


LOCK_TIMEOUT_ERROR = 1222   # SQL Server: Lock request time out period exceeded


def _code(exc: Exception) -> int | None:
    return exc.args[0] if exc.args and isinstance(exc.args[0], int) else None


def operational_message(exc: pymssql.OperationalError) -> str:
    """Geçici veritabanı hatalarının kullanıcı mesajı (hepsi 503)."""
    if _code(exc) == LOCK_TIMEOUT_ERROR:
        return "Kayıtlar şu anda başka bir işlem tarafından kullanılıyor; biraz sonra tekrar deneyin"
    # FreeTDS sorgu zaman aşımı: "DB-Lib error message 20003 … connection timed out" (kod 20003 veya 20047 gelir)
    if "timed out" in str(exc).lower():
        return "Sorgu zaman aşımına uğradı; daha kısa bir zaman aralığı seçin veya biraz sonra tekrar deneyin"
    return "Veritabanına şu anda ulaşılamıyor; biraz sonra tekrar deneyin"


def install(app: FastAPI) -> None:
    @app.exception_handler(pymssql.OperationalError)
    async def _operational(_: Request, exc: pymssql.OperationalError) -> JSONResponse:
        # Bağlantı kurulamadı, kilit beklemesi veya sorgu zaman aşımı: 500 yerine geçici hata (istemci tekrar dener)
        log.warning("geçici veritabanı hatası: %s", exc)
        return JSONResponse(status_code=503, content={"detail": operational_message(exc)})

    @app.exception_handler(pymssql.IntegrityError)
    async def _integrity(_: Request, exc: pymssql.IntegrityError) -> JSONResponse:
        status, detail = _message(exc)
        return JSONResponse(status_code=status, content={"detail": detail})
