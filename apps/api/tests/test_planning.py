"""Hat planı aralık yazımı (apply_range): bölme, kırpma, temizleme ve birleştirme."""

from datetime import date

from mes_api.routers.planning import PlanRow, apply_range


def d(day: int, month: int = 12) -> date:
    return date(2026, month, day)


def spans(rows: list[PlanRow]) -> list[tuple]:
    return [(r.start, r.end, r.pattern_id) for r in rows]


def test_insert_into_empty_line():
    assert spans(apply_range([], d(1), d(14), 1, 9)) == [(d(1), d(14), 1)]


def test_temporary_range_splits_open_ended_default():
    # Varsayılan: 1 Aralık'tan itibaren süresiz 2 vardiya; 8–14 Aralık 3 vardiya → süresiz kayıt ikiye bölünür
    rows = [PlanRow(d(1), None, 2, 5)]
    out = apply_range(rows, d(8), d(14), 3, 9)
    assert spans(out) == [(d(1), d(7), 2), (d(8), d(14), 3), (d(15), None, 2)]
    assert out[0].created_by == 5 and out[1].created_by == 9 and out[2].created_by == 5   # kırpılan parça sahibini korur


def test_open_ended_range_replaces_the_future():
    rows = [PlanRow(d(1), d(14), 1), PlanRow(d(15), d(31), 3), PlanRow(date(2027, 1, 1), None, 2)]
    assert spans(apply_range(rows, d(10), None, 2, 9)) == [(d(1), d(9), 1), (d(10), None, 2)]


def test_clearing_a_range_restores_fallback():
    rows = [PlanRow(d(1), d(31), 1)]
    assert spans(apply_range(rows, d(10), d(12), None, 9)) == [(d(1), d(9), 1), (d(13), d(31), 1)]


def test_adjacent_ranges_with_same_pattern_merge():
    rows = [PlanRow(d(1), d(7), 1), PlanRow(d(15), None, 1)]
    assert spans(apply_range(rows, d(8), d(14), 1, 9)) == [(d(1), None, 1)]


def test_exact_overwrite_and_no_overlap_kept():
    rows = [PlanRow(d(1), d(7), 1), PlanRow(d(8), d(14), 2)]
    assert spans(apply_range(rows, d(8), d(14), 3, 9)) == [(d(1), d(7), 1), (d(8), d(14), 3)]
