"""OEE motoru — beklenen değerler elle hesaplanmıştır."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from mes_api.oee import intervals as iv
from mes_api.oee.calendar import PlannedStopDef, PlanRange, PlantPlan, ShiftDef, planned_windows, shift_instances
from mes_api.oee.engine import Downtime, MachineData, OrderRun, compute, periods

IST = ZoneInfo("Europe/Istanbul")   # UTC+3, yaz saati yok
BER = ZoneInfo("Europe/Berlin")     # 2026-10-25 03:00'te yaz saati biter


def utc(h, m=0, day=19):
    return datetime(2026, 10, day, h, m)


DAY_SHIFT = ShiftDef(1, "Gündüz", time(8), time(16), 127, (PlannedStopDef("Yemek", time(12), 30),))


def windows(shifts, start, end, tz=IST):
    return planned_windows(shift_instances(shifts, start, end, tz))


def machine(**overrides) -> MachineData:
    # Yerel 08:00–16:00 = UTC 05:00–13:00; yemek UTC 09:00–09:30
    base = dict(
        machine_id=1,
        scrap_source="plc",
        state_intervals=[(utc(5), utc(13))],
        downtimes=[
            Downtime(utc(6), utc(6, 30), "unplanned"),
            Downtime(utc(7), utc(7, 20), None),              # nedeni atanmamış
            Downtime(utc(8), utc(8, 10), "changeover"),
            Downtime(utc(10), utc(10, 30), "planned"),        # planlı bakım
        ],
        total_buckets={utc(5, 30): 600, utc(9, 10): 50},     # 09:10 yemek molasında
        scrap_buckets={utc(5, 31): 30},
        manual_scrap=[],
        order_runs=[OrderRun(utc(5), None, product_id=7)],
        ideal_cycle_by_product={7: 30.0},
    )
    base.update(overrides)
    return MachineData(**base)


def run(data, start=utc(-3 + 24, day=18), end=utc(21), now=utc(23)):
    shifts, stops = windows([DAY_SHIFT], start, end)
    return compute(data, (start, end), shifts, stops, now)


def test_full_day_hand_calculated():
    r = run(machine())
    # Vardiya 480 dk; planlı = 480 − 30 yemek − 30 planlı bakım = 420 dk
    assert r.shift_seconds == 480 * 60
    assert r.planned_seconds == 420 * 60
    # Kayıplar: 30 plansız + 20 atanmamış + 10 ürün değişimi = 60 dk → çalışma 360 dk
    assert (r.unplanned_downtime_seconds, r.unassigned_downtime_seconds, r.changeover_seconds) == (1800, 1200, 600)
    assert r.run_seconds == 360 * 60
    assert r.total_count == 600 and r.off_plan_count == 50 and r.scrap_count == 30
    assert r.availability == pytest.approx(360 / 420)
    assert r.performance == pytest.approx(600 * 30 / (360 * 60))     # 300 / 360
    assert r.quality == pytest.approx(570 / 600)
    assert r.oee == pytest.approx((360 / 420) * (300 / 360) * 0.95)
    d = r.as_dict()
    assert d["losses"] == {"availability_seconds": 3600, "unattributed_seconds": 0, "performance_seconds": 3600,
                           "quality_seconds": 900, "fully_productive_seconds": 17100}


def test_gap_production_is_reported_not_counted_in_oee():
    # Bağlantı kesintisinden sonra 840 adet tek dakikaya geldi (zamanı bilinmiyor): OEE aynı kalmalı
    base = run(machine())
    r = run(machine(gap_total_buckets={utc(9, 40): 840}, gap_scrap_buckets={utc(9, 40): 12}))
    assert (r.total_count, r.scrap_count, r.gap_count) == (600, 30, 840)
    assert (r.performance, r.oee) == (base.performance, base.oee)
    assert any("840 adet" in w for w in r.as_dict()["warnings"]) and r.as_dict()["gap_count"] == 840


def test_no_data_is_excluded_not_penalized():
    r = run(machine(state_intervals=[(utc(5), utc(12))]))        # 12:00–13:00 veri yok
    assert r.no_data_seconds == 3600
    assert r.planned_seconds == 360 * 60
    assert r.run_seconds == 300 * 60
    assert any("veri yok" in w for w in r.as_dict()["warnings"])


def test_open_downtime_and_future_are_clipped_to_now():
    data = machine(downtimes=[Downtime(utc(12), None, "unplanned")], state_intervals=[(utc(5), None)])
    r = run(data, now=utc(12, 30))
    # Vardiya şimdiye kadar: 05:00–12:30 = 450 dk, yemek 30 → planlı 420, açık duruş 30 dk
    assert r.planned_seconds == 420 * 60
    assert r.run_seconds == 390 * 60


def test_without_order_performance_is_unknown():
    # Planlı dilimler: 05:00–09:00, 09:30–10:00, 10:30–13:00; hepsinde iş emirsiz üretim var
    buckets = {utc(5, 30): 600, utc(9, 40): 10, utc(11): 10}
    for orders in ([], [OrderRun(utc(5), None, product_id=8)]):        # 8: ideal çevrim tanımsız
        r = run(machine(order_runs=orders, total_buckets=buckets))
        assert r.unattributed_count == 620
        assert r.unattributed_run_seconds == r.run_seconds
        assert r.performance is None and r.oee is None
        assert r.availability is not None and r.quality is not None
        assert "performans hesaplanamadı" in r.as_dict()["warnings"][0]


def test_late_order_start_excludes_only_the_unknown_slice():
    # İş emri 06:00'da başlatıldı; 05:00–06:00 arasında 60 adet iş emirsiz üretildi
    data = machine(total_buckets={utc(5, 30): 60, utc(7, 30): 600}, order_runs=[OrderRun(utc(6), None, product_id=7)])
    r = run(data)
    assert r.run_seconds == 360 * 60
    assert r.unattributed_count == 60 and r.unattributed_run_seconds == 3600
    assert r.total_count == 660
    assert r.performance == pytest.approx(600 * 30 / (300 * 60))
    assert r.quality == pytest.approx(630 / 660)
    assert r.oee == pytest.approx((360 / 420) * 1.0 * (630 / 660))
    d = r.as_dict()
    assert d["losses"]["unattributed_seconds"] == 3600 and d["losses"]["performance_seconds"] == 0
    assert d["losses"]["availability_seconds"] + 3600 + 0 + d["losses"]["quality_seconds"] + d["losses"]["fully_productive_seconds"] == 420 * 60
    assert "performans bu 1 sa hariç hesaplandı" in d["warnings"][0]


def test_idle_time_without_order_is_still_a_speed_loss():
    # İş emri 10:30'da başladı; öncesinde iş emirsiz ama üretimsiz çalışma → hız kaybı (paydada kalır)
    data = machine(total_buckets={utc(11): 100}, scrap_buckets={}, order_runs=[OrderRun(utc(10, 30), None, product_id=7)])
    r = run(data)
    assert r.unattributed_count == 0 and r.unattributed_run_seconds == 0
    assert r.performance == pytest.approx(100 * 30 / (360 * 60))


def test_product_change_uses_each_products_ideal_cycle():
    data = machine(
        total_buckets={utc(5, 30): 100, utc(11, 0): 200},
        scrap_buckets={},
        order_runs=[OrderRun(utc(5), utc(10), 7), OrderRun(utc(10), None, 8)],
        ideal_cycle_by_product={7: 30.0, 8: 10.0},
    )
    r = run(data)
    assert r.ideal_output_seconds == 100 * 30 + 200 * 10


def test_manual_scrap_source():
    data = machine(scrap_source="manual", scrap_buckets={utc(5, 31): 999}, manual_scrap=[(utc(6, 5), 12), (utc(9, 5), 5)])
    r = run(data)
    assert r.scrap_count == 12   # 09:05 yemek molasında → dahil değil; PLC sayacı yok sayılır


def test_no_production_gives_zero_oee():
    r = run(machine(total_buckets={}, scrap_buckets={}))
    assert r.performance == 0 and r.quality is None and r.oee == 0


def test_aggregation_is_time_weighted():
    a = run(machine())
    b = run(machine(downtimes=[], total_buckets={utc(5, 30): 720}, scrap_buckets={}))
    total = a + b
    assert total.machine_count == 2
    assert total.availability == pytest.approx((a.run_seconds + b.run_seconds) / (a.planned_seconds + b.planned_seconds))
    assert total.availability != pytest.approx((a.availability + b.availability) / 2)


def test_aggregation_with_unknown_slice():
    a = run(machine(total_buckets={utc(5, 30): 60, utc(7, 30): 600}, order_runs=[OrderRun(utc(6), None, product_id=7)]))
    b = run(machine())
    total = a + b
    assert total.unattributed_count == 60
    assert total.performance == pytest.approx((a.ideal_output_seconds + b.ideal_output_seconds) / (300 * 60 + 360 * 60))


def test_outside_shift_window_is_empty():
    shifts, stops = windows([DAY_SHIFT], utc(14), utc(20))
    r = compute(machine(), (utc(14), utc(20)), shifts, stops, utc(23))
    assert r.planned_seconds == 0 and r.availability is None


# --- Takvim ---------------------------------------------------------------------

def test_night_shift_crosses_midnight_with_planned_stop():
    night = ShiftDef(2, "Gece", time(22), time(6), 127, (PlannedStopDef("Yemek", time(2), 30),))
    inst = shift_instances([night], utc(0), utc(23, 59), IST)
    i = next(x for x in inst if x.local_date.isoformat() == "2026-10-19")
    assert (i.start, i.end) == (utc(19), utc(3, day=20))
    assert i.planned_stops == ((utc(23), utc(23, 30)),)
    assert i.named_stops == (("Yemek", utc(23), utc(23, 30)),)


def test_line_plan_selects_shifts_per_line():
    # Gündüz 08–16 ve Akşam 16–24 (yerel); hat 2'nin planı yalnızca gündüz, hat 1 plansız (bütün vardiyalar)
    evening = ShiftDef(2, "Akşam", time(16), time(0), 127, (PlannedStopDef("Çay", time(20), 15),))
    inst = shift_instances([DAY_SHIFT, evening], utc(-3 + 24, day=18), utc(21), IST)
    plan = PlantPlan(inst, {1: 0, 2: 0}, {2: [PlanRange(date(2026, 10, 1), None, frozenset({1}))]})
    assert plan.for_line(1).shift_windows == [(utc(5), utc(21))]
    assert plan.for_line(2).shift_windows == [(utc(5), utc(13))]
    assert plan.for_line(2).planned_stops == [(utc(9), utc(9, 30))]
    assert plan.for_line(1) is plan.for_line(1)                       # önbellek

    # Akşam vardiyasındaki 2 saatlik duruş yalnızca iki vardiyada da çalışan hatta kayıptır
    data = machine(state_intervals=[(utc(5), utc(21))], downtimes=[Downtime(utc(14), utc(16), "unplanned")])
    all_shifts = compute(data, (utc(5), utc(21)), plan.for_line(1).shift_windows, plan.for_line(1).planned_stops, utc(23))
    day_only = compute(data, (utc(5), utc(21)), plan.for_line(2).shift_windows, plan.for_line(2).planned_stops, utc(23))
    assert all_shifts.unplanned_downtime_seconds == 7200 and day_only.unplanned_downtime_seconds == 0
    assert day_only.planned_seconds == (480 - 30) * 60


def test_line_plan_changes_by_date_and_empty_pattern():
    # 19–20 Ekim: 1 vardiya; 21 Ekim: üretim yok (boş düzen); 22 Ekim: plan yok → bütün vardiyalar
    evening = ShiftDef(2, "Akşam", time(16), time(0), 127, ())
    inst = shift_instances([DAY_SHIFT, evening], utc(0), utc(0, day=23), IST)
    plan = PlantPlan(inst, {7: 0}, {7: [PlanRange(date(2026, 10, 19), date(2026, 10, 20), frozenset({1})),
                                         PlanRange(date(2026, 10, 21), date(2026, 10, 21), frozenset())]})
    by_day: dict[str, list[str]] = {}
    for i in plan.for_line(7).instances:
        by_day.setdefault(i.local_date.isoformat(), []).append(i.name)
    assert by_day == {"2026-10-19": ["Gündüz"], "2026-10-20": ["Gündüz"], "2026-10-22": ["Gündüz", "Akşam"]}


def test_plan_day_is_the_shift_start_day():
    # Gece vardiyası 22–06: 20 Ekim gecesi 20 Ekim planına aittir (21 Ekim sabahına sarksa da)
    night = ShiftDef(3, "Gece", time(22), time(6), 127, ())
    inst = shift_instances([night], utc(0, day=20), utc(0, day=22), IST)
    plan = PlantPlan(inst, {1: 0}, {1: [PlanRange(date(2026, 10, 21), None, frozenset())]})
    # 19 Ekim gecesi pencereye sarkar; 21 Ekim gecesi "üretim yok" planına düşer
    assert [i.local_date.isoformat() for i in plan.for_line(1).instances] == ["2026-10-19", "2026-10-20"]


def test_line_uses_only_its_site_shifts():
    f1 = ShiftDef(1, "F1 Gündüz", time(8), time(16), 127, (), site_id=1)
    f2 = ShiftDef(2, "F2 Gündüz", time(7), time(15), 127, (), site_id=2)
    inst = shift_instances([f1, f2], utc(0), utc(23), IST)
    plan = PlantPlan(inst, {10: 1, 20: 2})
    assert plan.for_line(10).shift_windows == [(utc(5), utc(13))]
    assert plan.for_line(20).shift_windows == [(utc(4), utc(12))]


def test_shift_versions_apply_from_their_day():
    # 21 Ekim'den itibaren gündüz vardiyası 07–15 ve yemeği 11:30'da
    v1 = ShiftDef(1, "Gündüz", time(8), time(16), 127, (PlannedStopDef("Yemek", time(12), 30),))
    v2 = ShiftDef(1, "Gündüz", time(7), time(15), 127, (PlannedStopDef("Yemek", time(11, 30), 30),), valid_from=date(2026, 10, 21))
    inst = shift_instances([v2, v1], utc(0, day=20), utc(0, day=22), IST)
    assert [(i.local_date.isoformat(), i.start, i.end) for i in inst] == [
        ("2026-10-20", utc(5, day=20), utc(13, day=20)),
        ("2026-10-21", utc(4, day=21), utc(12, day=21)),
    ]
    assert inst[1].planned_stops == ((utc(8, 30, day=21), utc(9, day=21)),)


def test_shift_starting_later_has_no_earlier_instances():
    new = ShiftDef(5, "Ek vardiya", time(16), time(0), 127, (), valid_from=date(2026, 10, 21))
    inst = shift_instances([new], utc(0, day=19), utc(0, day=23), IST)
    assert [i.local_date.isoformat() for i in inst] == ["2026-10-21", "2026-10-22"]


def test_days_mask_respected():
    weekdays = ShiftDef(1, "Gündüz", time(8), time(16), 0b0011111, ())   # Pzt–Cum
    inst = shift_instances([weekdays], datetime(2026, 10, 19), datetime(2026, 10, 26), IST)  # Pzt–Pzt
    assert [i.local_date.weekday() for i in inst] == [0, 1, 2, 3, 4]


def test_dst_end_night_shift_is_nine_hours():
    night = ShiftDef(2, "Gece", time(22), time(6), 127, ())
    inst = shift_instances([night], datetime(2026, 10, 24, 12), datetime(2026, 10, 25, 12), BER)
    i = next(x for x in inst if x.local_date.isoformat() == "2026-10-24")
    assert i.end - i.start == timedelta(hours=9)


def test_periods_day_hour_week_and_dst():
    day = periods(datetime(2026, 10, 24, 22), datetime(2026, 10, 26, 23), "day", BER)
    lengths = {p.label: (p.end - p.start).total_seconds() / 3600 for p in day}
    assert lengths["2026-10-25"] == 25
    hours = periods(utc(5), utc(8), "hour", IST)
    assert [p.label for p in hours] == ["2026-10-19 08:00", "2026-10-19 09:00", "2026-10-19 10:00"]
    weeks = periods(datetime(2026, 10, 19), datetime(2026, 11, 2), "week", IST)
    assert [p.label for p in weeks] == ["2026-W43", "2026-W44", "2026-W45"]


# --- Aralık işlemleri ---------------------------------------------------------------

def test_interval_operations():
    a = [(utc(1), utc(5)), (utc(4), utc(6)), (utc(8), utc(9))]
    assert iv.normalize(a) == [(utc(1), utc(6)), (utc(8), utc(9))]
    assert iv.subtract([(utc(1), utc(10))], [(utc(2), utc(3)), (utc(5), utc(6))]) == [(utc(1), utc(2)), (utc(3), utc(5)), (utc(6), utc(10))]
    assert iv.intersect([(utc(1), utc(5))], [(utc(3), utc(8))]) == [(utc(3), utc(5))]
    norm = iv.normalize(a)
    assert iv.contains(norm, utc(5, 59)) and not iv.contains(norm, utc(6)) and not iv.contains(norm, utc(7))


def test_month_of_hourly_periods_is_fast():
    import time as _t
    start = datetime(2026, 9, 30, 21)
    buckets = {start + timedelta(minutes=i): 2 for i in range(31 * 24 * 60)}
    data = machine(state_intervals=[(start, None)], downtimes=[], total_buckets=buckets, scrap_buckets={})
    end = start + timedelta(days=31)
    shifts, stops = windows([DAY_SHIFT], start, end)
    t0 = _t.perf_counter()
    total = sum(compute(data, (p.start, p.end), shifts, stops, end).total_count for p in periods(start, end, "hour", IST))
    assert _t.perf_counter() - t0 < 3.0
    assert total == 31 * (480 - 30) * 2   # yalnızca planlı süredeki adetler
