"""Aylık birim fiyatlar: elektrik, su, doğalgaz ve kullanıcının eklediği kalemler (ARCHITECTURE §14.3)."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

import pymssql
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from mes_api import crud
from mes_api.db import execute, fetch_all, fetch_one
from mes_api.deps import any_user, can_configure, get_db
from mes_api.routers.hierarchy import resolve_site
from mes_api.security import TokenUser

router = APIRouter(prefix="/api", tags=["utilities"])

ELECTRICITY = "electricity"
UtilityName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
_SIX = Decimal("0.000001")


class UtilityIn(BaseModel):
    name: UtilityName
    unit: Unit


class UtilityPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: UtilityName | None = None
    unit: Unit | None = None


class PriceIn(BaseModel):
    """Birim fiyat ya da fatura tutarı + miktarı. Üçü de boşsa o ayın kaydı silinir."""

    utility_id: int
    unit_price: Decimal | None = Field(default=None, gt=0, lt=10**9)
    invoice_quantity: Decimal | None = Field(default=None, gt=0, lt=10**12, decimal_places=3)
    invoice_amount: Decimal | None = Field(default=None, gt=0, lt=10**12, decimal_places=2)
    note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _resolve(self) -> PriceIn:
        if (self.invoice_quantity is None) != (self.invoice_amount is None):
            raise ValueError("Fatura tutarı ve miktarı birlikte girilmeli")
        price = self.invoice_amount / self.invoice_quantity if self.invoice_amount and self.invoice_quantity else self.unit_price
        if price is not None:
            price = price.quantize(_SIX, ROUND_HALF_UP)
            if price <= 0:
                raise ValueError("Birim fiyat çok küçük")
        self.unit_price = price
        return self


class PricesIn(BaseModel):
    prices: list[PriceIn] = Field(max_length=100)


@router.get("/utilities", dependencies=[Depends(any_user)])
def list_utilities(conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    rows = fetch_all(conn, """SELECT u.id, u.code, u.name, u.unit,
                                     CAST(CASE WHEN EXISTS (SELECT 1 FROM dbo.utility_prices p WHERE p.utility_id = u.id) THEN 1 ELSE 0 END AS bit) AS has_prices
                              FROM dbo.utilities u ORDER BY u.sort_order, u.id""")
    return rows


@router.post("/utilities", status_code=201, dependencies=[Depends(can_configure)])
def create_utility(body: UtilityIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    new_id = crud.insert(conn, "utilities", body.model_dump())
    conn.commit()
    return {"id": new_id, "code": None, **body.model_dump(), "has_prices": False}


def _has_prices(conn: pymssql.Connection, utility_id: int) -> bool:
    return fetch_one(conn, "SELECT TOP 1 1 AS x FROM dbo.utility_prices WHERE utility_id = %s", (utility_id,)) is not None


@router.patch("/utilities/{utility_id}", status_code=204, dependencies=[Depends(can_configure)])
def update_utility(utility_id: int, body: UtilityPatch, conn: pymssql.Connection = Depends(get_db)) -> Response:
    row = crud.get_or_404(conn, "utilities", utility_id, "code, unit", "Kalem")
    changes = body.model_dump(exclude_none=True)
    if changes.get("unit", row["unit"]) != row["unit"]:
        if row["code"] == ELECTRICITY:
            raise HTTPException(status.HTTP_409_CONFLICT, "Elektriğin birimi kWh'dir; değiştirilemez")
        if _has_prices(conn, utility_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "Bu kaleme fiyat girilmiş; birim değişirse eski fiyatlar yanlış olur. Yeni kalem ekleyin")
    crud.update(conn, "utilities", utility_id, changes)
    conn.commit()
    return Response(status_code=204)


@router.delete("/utilities/{utility_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_utility(utility_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    if crud.get_or_404(conn, "utilities", utility_id, "code", "Kalem")["code"] is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Elektrik silinemez; enerji raporu kullanıyor")
    if _has_prices(conn, utility_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Bu kaleme fiyat girilmiş; önce fiyatlarını silin")
    crud.delete(conn, "utilities", utility_id, "Kalem")
    conn.commit()
    return Response(status_code=204)


def _price_out(r: dict) -> dict:
    return {"utility_id": r["utility_id"], "month": r["month"].strftime("%Y-%m"), "note": r["note"],
            **{k: None if r[k] is None else float(r[k]) for k in ("unit_price", "invoice_quantity", "invoice_amount")}}


@router.get("/utility-prices", dependencies=[Depends(any_user)])
def list_prices(year: int = Query(ge=2000, le=2100), site_id: int | None = None, conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    site = resolve_site(conn, site_id)
    return [_price_out(r) for r in fetch_all(conn, """
        SELECT utility_id, month, unit_price, invoice_quantity, invoice_amount, note FROM dbo.utility_prices
        WHERE site_id = %s AND month >= %s AND month < %s ORDER BY month, utility_id""", (site, f"{year}-01-01", f"{year + 1}-01-01"))]


@router.put("/utility-prices/{month}", status_code=204)
def save_prices(body: PricesIn, month: str = Path(pattern=r"^20\d\d-(0[1-9]|1[0-2])$"), site_id: int | None = None,
                user: TokenUser = Depends(can_configure), conn: pymssql.Connection = Depends(get_db)) -> Response:
    """Bir ayın fiyatlarını kaydeder; gövdede olmayan kalemlere dokunmaz."""
    site, first = resolve_site(conn, site_id), f"{month}-01"
    known = {r["id"] for r in fetch_all(conn, "SELECT id FROM dbo.utilities")}
    for p in body.prices:
        if p.utility_id not in known:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Bilinmeyen kalem")
        execute(conn, "DELETE FROM dbo.utility_prices WHERE site_id = %s AND utility_id = %s AND month = %s", (site, p.utility_id, first))
        if p.unit_price is not None:
            execute(conn, """INSERT INTO dbo.utility_prices (site_id, utility_id, month, unit_price, invoice_quantity, invoice_amount, note, updated_by)
                             VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (site, p.utility_id, first, p.unit_price, p.invoice_quantity, p.invoice_amount, (p.note or "").strip() or None, user.id))
    conn.commit()
    return Response(status_code=204)


def electricity_prices(conn: pymssql.Connection, site_id: int) -> dict[date, float]:
    return {r["month"]: float(r["unit_price"]) for r in fetch_all(conn, """
        SELECT p.month, p.unit_price FROM dbo.utility_prices p JOIN dbo.utilities u ON u.id = p.utility_id
        WHERE u.code = %s AND p.site_id = %s""", (ELECTRICITY, site_id))}


def price_for(prices: dict[date, float], month: date) -> tuple[float, date] | None:
    """Ayın fiyatı ve alındığı ay. Faturası girilmemiş ayda en son önceki ayın fiyatı kullanılır (tahmini)."""
    source = max((m for m in prices if m <= month), default=None)
    return None if source is None else (prices[source], source)
