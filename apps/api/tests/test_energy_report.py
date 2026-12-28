"""Enerji raporunun saf hesapları: karşılaştırma dönemi, toplam kapsamı, demand ve ısı haritası."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from mes_api.oee.engine import periods
from mes_api.oee.window import resolve_window
from mes_api.routers.energy_reports import _bucket, _ceil, _floor, _heatmap, _peak, _tr, comparable_end, covers, previous_start, top_level

IST = ZoneInfo("Europe/Istanbul")


def row(ts, delta, kind="e_active_import", gap=False):
    return {"bucket_ts": ts, "kind": kind, "is_gap": gap, "delta": delta}


def test_presets_follow_plant_calendar():
    now = datetime(2026, 3, 1, 10)
    assert resolve_window("last_month", None, None, IST, None, now)[:2] == (datetime(2026, 1, 31, 21), datetime(2026, 2, 28, 21))
    assert resolve_window("this_year", None, None, IST, None, now)[:2] == (datetime(2025, 12, 31, 21), datetime(2026, 12, 31, 21))


def test_previous_period_keeps_calendar_length():
    march = (datetime(2026, 2, 28, 21), datetime(2026, 3, 31, 21))
    prev = previous_start("this_month", *march, IST)
    assert prev == datetime(2026, 1, 31, 21)
    # Mart'ın 10. günündeyiz: Şubat'ın da ilk 10 günü sayılır; ay bitince Şubat'ın tamamı
    assert comparable_end(prev, *march, datetime(2026, 3, 10, 21)) == prev + timedelta(days=10)
    assert comparable_end(prev, *march, datetime(2026, 3, 31, 12)) == march[0]
    assert comparable_end(prev, *march, datetime(2026, 5, 1)) == march[0]
    assert previous_start("this_year", datetime(2025, 12, 31, 21), datetime(2026, 12, 31, 21), IST) == datetime(2024, 12, 31, 21)
    assert previous_start(None, datetime(2026, 3, 5), datetime(2026, 3, 8), IST) == datetime(2026, 3, 2)


def test_partial_previous_period_is_not_compared():
    start, end = datetime(2025, 1, 1), datetime(2026, 1, 1)
    assert covers(datetime(2024, 6, 1), start, end) and covers(datetime(2025, 1, 10), start, end)
    assert not covers(datetime(2025, 11, 20), start, end) and not covers(None, start, end)


def test_quarter_and_month_periods():
    q = periods(datetime(2026, 1, 1, 20, 45), datetime(2026, 1, 1, 21, 30), "quarter", IST)
    assert [p.label for p in q] == ["2026-01-01 23:45", "2026-01-02 00:00", "2026-01-02 00:15"]
    m = periods(datetime(2025, 12, 31, 21), datetime(2026, 3, 31, 21), "month", IST)
    assert [p.label for p in m] == ["2026-01", "2026-02", "2026-03"]
    assert m[1].start == datetime(2026, 1, 31, 21) and m[1].end == datetime(2026, 2, 28, 21)


def test_total_counts_only_active_top_level_meters():
    def m(i, parent=None, active=True):
        return {"id": i, "parent_id": parent, "is_active": active}
    assert top_level([m(1), m(2, 1), m(3, 2), m(4)]) == [1, 4]
    assert top_level([m(1, active=False), m(2, 1)]) == [2]


def test_peak_demand_ignores_gap_and_reactive():
    t = datetime(2026, 1, 1)
    rows = [row(t, 2500), row(t + timedelta(minutes=15), 3000), row(t, 90000, gap=True), row(t, 99999, "e_reactive_q1")]
    assert _peak(rows) == (120.0, t + timedelta(minutes=15))   # 30 kWh × 4
    assert _peak([row(t, 5, gap=True)]) is None


def test_buckets_and_rounding():
    starts = [datetime(2026, 1, 1, 0), datetime(2026, 1, 1, 1)]
    parts = _bucket([row(datetime(2026, 1, 1, 0, 45), 1), row(datetime(2026, 1, 1, 1), 2)], starts)
    assert [[r["delta"] for r in b] for b in parts] == [[1], [2]]
    assert _floor(datetime(2026, 1, 1, 1, 29, 5)) == datetime(2026, 1, 1, 1, 15)
    assert _ceil(datetime(2026, 1, 1, 1, 29, 5)) == datetime(2026, 1, 1, 1, 30) and _ceil(datetime(2026, 1, 1, 1, 30)) == datetime(2026, 1, 1, 1, 30)


def test_heatmap_uses_local_day_and_marks_missing_hours():
    start, end = datetime(2025, 12, 31, 21), datetime(2026, 1, 2, 21)
    h = _heatmap([row(start, 100), row(start + timedelta(minutes=15), 200), row(start + timedelta(hours=26), 500), row(start + timedelta(hours=3), 9, gap=True)], IST, start, end)
    assert [d["date"] for d in h] == ["2026-01-01", "2026-01-02"]
    assert h[0]["hours"][0] == 3 and h[0]["hours"][3] is None and h[1]["hours"][2] == 5


def test_csv_uses_decimal_comma():
    assert _tr([{"a": 1.5, "b": None, "c": "x.y"}]) == [{"a": "1,500", "b": None, "c": "x.y"}]
