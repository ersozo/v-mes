"""Enerji analizörü modeli: analizörü okuyup DB_Energy'ye yazan PLC'yi taklit eder.

DB düzeni docs/plc/EnergyMeter.scl ile aynıdır (DB_Energy.Meter[1], 160 bayt).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from snap7 import util

ENERGY_DB_SIZE = 160
READ_INTERVAL = 1.0          # PLC'nin analizörü okuma aralığı (sn)
MODBUS_TIMEOUT = 0x80C8


@dataclass
class EnergyConfig:
    db: int = 100
    idle_kw: float = 2.0
    running_kw: float = 15.0
    power_factor: float = 0.9
    thd_i: float = 12.0
    initial_kwh: float = 100_000.0


@dataclass
class EnergyModel:
    config: EnergyConfig
    rng: random.Random
    kwh: float = 0.0
    kvarh: float = 0.0
    kw: float = 0.0
    update_count: int = 0
    comm_error_remaining: float = 0.0
    production_count: int = 0
    _since_read: float = 0.0

    def __post_init__(self) -> None:
        self.kwh = self.config.initial_kwh
        self.kvarh = self.kwh * self._tan()
        self.kw = self.config.idle_kw

    def _tan(self) -> float:
        return math.tan(math.acos(self.config.power_factor))

    def comm_error(self, seconds: float) -> None:
        """PLC ↔ analizör Modbus bağlantısı kopar; analizör saymaya devam eder."""
        self.comm_error_remaining = seconds

    def step(self, dt: float, running: bool, production_count: int = 0) -> None:
        target = self.config.running_kw if running else self.config.idle_kw
        self.kw += (target - self.kw) * min(1.0, dt / 5)
        self.kwh += self.kw * dt / 3600
        self.kvarh += self.kw * self._tan() * dt / 3600
        self.production_count = production_count
        self.comm_error_remaining = max(0.0, self.comm_error_remaining - dt)
        self._since_read += dt

    def write_db(self, db: bytearray) -> None:
        util.set_bool(db, 0, 1, True)
        if self.comm_error_remaining > 0:   # değerler son okunan hâliyle kalır
            util.set_bool(db, 0, 0, False)
            util.set_word(db, 2, MODBUS_TIMEOUT)
            return
        if self.update_count and self._since_read < READ_INTERVAL:
            return
        self._since_read = 0.0
        p = self.kw * 1000 * self.rng.uniform(0.98, 1.02)
        q = p * self._tan()
        s = math.hypot(p, q)
        u = [230 + self.rng.gauss(0, 0.6) for _ in range(3)]
        share = (0.34, 0.33, 0.33)
        reals = [
            *u, *((a + b) / 2 * math.sqrt(3) for a, b in ((u[0], u[1]), (u[1], u[2]), (u[2], u[0]))),
            *(s * k / v for k, v in zip(share, u)),
            *(p * k for k in share), p,
            *(q * k for k in share), q,
            *(s * k for k in share), s,
            *(2 + self.rng.uniform(0, 0.4) for _ in range(3)),
            *(self.config.thd_i + self.rng.uniform(-1, 1) for _ in range(3)),
            50 + self.rng.gauss(0, 0.01),
        ]
        for i, value in enumerate(reals):
            util.set_real(db, 8 + 4 * i, value)
        # Enerji birimi 0,01 kWh / 0,01 kvarh
        for i, count in enumerate((int(self.kwh * 100), int(self.kvarh * 100), 0, self.production_count, 0)):
            util.set_udint(db, 120 + 4 * i, count)
        self.update_count += 1
        util.set_udint(db, 4, self.update_count)
        util.set_word(db, 2, 0)
        util.set_bool(db, 0, 0, True)
