"""Birim fiyat kuralları ve maliyet hesabı."""

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from mes_api.routers.energy_reports import cost_of, full_cost, price_segments
from mes_api.routers.utilities import PriceIn, price_for

IST = ZoneInfo("Europe/Istanbul")
PRICES = {date(2026, 2, 1): 2.0, date(2026, 3, 1): 3.0}


def row(ts, delta, gap=False, kind="e_active_import"):
    return {"bucket_ts": ts, "kind": kind, "is_gap": gap, "delta": delta}


def test_price_from_invoice_or_direct():
    assert PriceIn(utility_id=1, invoice_amount=Decimal("1000"), invoice_quantity=Decimal("300"), unit_price=99).unit_price == Decimal("3.333333")
    assert PriceIn(utility_id=1, unit_price=Decimal("3.493698")).unit_price == Decimal("3.493698")
    assert PriceIn(utility_id=1).unit_price is None
    for bad in ({"invoice_amount": 10}, {"invoice_quantity": 10}, {"unit_price": 0}, {"unit_price": -1}, {"unit_price": Decimal("0.0000001")}):
        with pytest.raises(ValidationError):
            PriceIn(utility_id=1, **bad)


def test_missing_month_uses_latest_earlier_price_never_a_later_one():
    assert price_for(PRICES, date(2026, 2, 1)) == (2.0, date(2026, 2, 1))
    assert price_for(PRICES, date(2026, 7, 1)) == (3.0, date(2026, 3, 1))
    assert price_for(PRICES, date(2026, 1, 1)) is None


def test_cost_changes_at_local_month_boundary():
    seg = price_segments(PRICES, datetime(2025, 12, 31, 21), datetime(2026, 4, 30, 21), IST)
    assert [(s.month, s.price) for s in seg] == [(date(2026, 1, 1), None), (date(2026, 2, 1), 2.0), (date(2026, 3, 1), 3.0), (date(2026, 4, 1), 3.0)]
    # 1 Mart 00:00 yerel = 28 Şubat 21:00 UTC
    rows = [row(datetime(2026, 2, 28, 20, 45), 1000), row(datetime(2026, 2, 28, 21), 1000, gap=True), row(datetime(2026, 2, 28, 21), 5000, kind="e_reactive_q1")]
    assert cost_of(rows, seg) == (50.0, 0.0) and cost_of(rows, seg, True) == (30.0, 0.0) and full_cost(rows, seg) == 50
    january = row(datetime(2026, 1, 10), 400)
    assert cost_of([*rows, january], seg) == (50.0, 4.0) and full_cost([*rows, january], seg) is None
    assert cost_of([january], seg) == (None, 4.0)
