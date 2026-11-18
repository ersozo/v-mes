"""Vardiya takvimi: yerel saatle tanımlı vardiyalardan UTC aralıkları üretir (yaz saati geçişlerine dayanıklı)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from mes_api.oee.intervals import Interval, normalize


@dataclass(frozen=True)
class PlannedStopDef:
    name: str
    start_local: time
    duration_minutes: int


@dataclass(frozen=True)
class ShiftDef:
    """Bir vardiyanın bir sürümü. Aynı ``id`` ile birden çok sürüm verilebilir; her gün için ``valid_from``'u
    o güne en yakın (≤) sürüm geçerlidir. ``valid_from=None`` → başlangıçtan beri."""

    id: int
    name: str
    start_local: time
    end_local: time
    days_mask: int  # bit0 = Pazartesi … bit6 = Pazar (vardiyanın başladığı gün)
    planned_stops: tuple[PlannedStopDef, ...] = ()
    site_id: int = 0
    valid_from: date | None = None


@dataclass(frozen=True)
class ShiftInstance:
    shift_id: int
    name: str
    local_date: date          # vardiyanın başladığı yerel gün
    start: datetime           # UTC (naive)
    end: datetime             # UTC (naive)
    planned_stops: tuple[Interval, ...]
    named_stops: tuple[tuple[str, datetime, datetime], ...] = ()   # gösterim için; birleştirilmemiş
    site_id: int = 0

    @property
    def label(self) -> str:
        return f"{self.local_date.isoformat()} {self.name}"


def _to_utc(local_date: date, t: time, tz: ZoneInfo) -> datetime:
    # fold=0: yaz saatinden dönüşte tekrarlanan saatte ilk geçiş kullanılır
    return datetime.combine(local_date, t, tzinfo=tz).astimezone(UTC).replace(tzinfo=None)


def to_local(dt_utc: datetime, tz: ZoneInfo) -> datetime:
    return dt_utc.replace(tzinfo=UTC).astimezone(tz)


def _versions_by_shift(shifts: list[ShiftDef]) -> list[list[ShiftDef]]:
    """Vardiya başına sürümler, valid_from'a göre artan (None en başta)."""
    groups: dict[int, list[ShiftDef]] = {}
    for s in shifts:
        groups.setdefault(s.id, []).append(s)
    return [sorted(g, key=lambda v: v.valid_from or date.min) for g in groups.values()]


def _version_on(versions: list[ShiftDef], d: date) -> ShiftDef | None:
    current = None
    for v in versions:
        if v.valid_from is None or v.valid_from <= d:
            current = v
        else:
            break
    return current


def shift_instances(shifts: list[ShiftDef], start: datetime, end: datetime, tz: ZoneInfo) -> list[ShiftInstance]:
    """[start, end) UTC aralığıyla kesişen tüm vardiya örnekleri (başlangıca göre sıralı).

    Her gün için vardiyanın o gün geçerli sürümü kullanılır (vardiyanın başladığı yerel güne göre).
    """
    first = to_local(start, tz).date() - timedelta(days=1)
    last = to_local(end, tz).date()
    grouped = _versions_by_shift(shifts)
    result: list[ShiftInstance] = []
    d = first
    while d <= last:
        for versions in grouped:
            s = _version_on(versions, d)
            if s is None or not s.days_mask & (1 << d.weekday()):
                continue
            end_date = d if s.end_local > s.start_local else d + timedelta(days=1)
            s_start, s_end = _to_utc(d, s.start_local, tz), _to_utc(end_date, s.end_local, tz)
            if s_end <= start or s_start >= end:
                continue
            named = []
            for p in s.planned_stops:
                p_date = d if p.start_local >= s.start_local else d + timedelta(days=1)
                p_start = _to_utc(p_date, p.start_local, tz)
                named.append((p.name, p_start, p_start + timedelta(minutes=p.duration_minutes)))
            stops = normalize((a, b) for _, a, b in named)
            result.append(ShiftInstance(s.id, s.name, d, s_start, s_end, tuple(stops), tuple(sorted(named, key=lambda n: n[1])), s.site_id))
        d += timedelta(days=1)
    return sorted(result, key=lambda i: (i.start, i.shift_id))


def planned_windows(instances: list[ShiftInstance]) -> tuple[list[Interval], list[Interval]]:
    """(vardiya aralıkları, planlı duruş aralıkları) — ikisi de birleştirilmiş."""
    return normalize((i.start, i.end) for i in instances), normalize(p for i in instances for p in i.planned_stops)


@dataclass(frozen=True)
class MachinePlan:
    """Bir hattın (ve makinelerinin) planlı üretim zamanı."""

    instances: list[ShiftInstance]
    shift_windows: list[Interval]
    planned_stops: list[Interval]


@dataclass(frozen=True)
class PlanRange:
    """Hat planı kaydı: [start, end] yerel günleri (end None → süresiz) boyunca yalnızca ``shift_ids`` çalışır."""

    start: date
    end: date | None
    shift_ids: frozenset[int]

    def covers(self, d: date) -> bool:
        return self.start <= d and (self.end is None or d <= self.end)


class PlantPlan:
    """Hat bazında üretim planı: fabrika vardiya örneklerinden hattın o gün çalıştığı vardiyaları seçer.

    ``line_sites``: hat → fabrika. ``plans``: hat → plan kayıtları (çakışmaz). Bir vardiya örneği, başladığı yerel
    günü kapsayan plan kaydının düzeninde varsa planlıdır; o günü kapsayan kayıt yoksa fabrikanın bütün vardiyaları
    planlıdır. Tekil makine tek makineli hattır; makineler hattının planını kullanır.
    """

    def __init__(self, instances: list[ShiftInstance], line_sites: dict[int, int], plans: dict[int, list[PlanRange]] | None = None):
        self._instances = instances
        self._line_sites = line_sites
        self._plans = plans or {}
        self._cache: dict[int, MachinePlan] = {}

    def _planned(self, ranges: list[PlanRange], i: ShiftInstance) -> bool:
        for r in ranges:
            if r.covers(i.local_date):
                return i.shift_id in r.shift_ids
        return True

    def for_line(self, line_id: int) -> MachinePlan:
        plan = self._cache.get(line_id)
        if plan is None:
            site = self._line_sites.get(line_id)
            ranges = self._plans.get(line_id, [])
            inst = [i for i in self._instances if i.site_id == site and self._planned(ranges, i)]
            plan = self._cache[line_id] = MachinePlan(inst, *planned_windows(inst))
        return plan
