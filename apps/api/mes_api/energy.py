"""Analizör verisinin PLC'deki düzenleri.

- vmes: DB_Energy (docs/plc/EnergyMeter.scl); packages/contracts/test-vectors/energy.json ile aynı olmalıdır.
- energy_suite: PLC'de hazır bulunan "EnS_typeEnergyAdv" yapısı; herhangi bir DB'nin herhangi bir ofsetinde olabilir.
"""

from __future__ import annotations

from typing import Literal

Layout = Literal["vmes", "energy_suite"]

METER_STRIDE = 160   # analizör başına bayt
ENERGY_SUITE_STRIDE = 130

_REALS = (
    "u_l1n", "u_l2n", "u_l3n", "u_l12", "u_l23", "u_l31",
    "i_l1", "i_l2", "i_l3",
    "p_l1", "p_l2", "p_l3", "p_total",
    "q_l1", "q_l2", "q_l3", "q_total",
    "s_l1", "s_l2", "s_l3", "s_total",
    "thd_u_l1", "thd_u_l2", "thd_u_l3", "thd_i_l1", "thd_i_l2", "thd_i_l3",
    "frequency",
)
_COUNTERS = ("e_active_import", "e_reactive_q1", "e_reactive_q4", "production_count", "e_active_export")

# (ad, S7 tipi, analizör başlangıcına göre bayt, bit)
FIELDS: tuple[tuple[str, str, int, int | None], ...] = (
    ("comm_ok", "X", 0, 0),
    ("enabled", "X", 0, 1),
    ("error_code", "WORD", 2, None),
    ("update_count", "DWORD", 4, None),
    *((name, "REAL", 8 + 4 * i, None) for i, name in enumerate(_REALS)),
    *((name, "DWORD", 120 + 4 * i, None) for i, name in enumerate(_COUNTERS)),
)


# Güç faktörü (40–52) ve görünür enerji (104) okunmaz: V-MES güç faktörünü P/S'den hesaplar.
_ENERGY_SUITE_REALS = (
    "u_l1n", "u_l2n", "u_l3n", "u_l12", "u_l23", "u_l31", "i_l1", "i_l2", "i_l3", "frequency",
    None, None, None, None,
    "s_l1", "s_l2", "s_l3", "s_total", "p_l1", "p_l2", "p_l3", "p_total", "q_l1", "q_l2", "q_l3", "q_total",
)
ENERGY_SUITE_FIELDS: tuple[tuple[str, str, int, int | None], ...] = (
    *((name, "REAL", 4 * i, None) for i, name in enumerate(_ENERGY_SUITE_REALS) if name),
    ("e_active_import", "LREAL", 112, None),
    ("e_reactive_q1", "LREAL", 120, None),   # toplam reaktif enerji; endüktif / kapasitif ayrımı yoktur
    ("status", "WORD", 128, None),
)


def meter_addresses(db: int, index: int, offset: int = 0, layout: Layout = "vmes", energy_address: str | None = None) -> list[tuple[str, str]]:
    """Analizörün alanlarının S7 adresleri: [(ad, "DB100,REAL8"), …]

    offset: yapının (dizi ise ilk elemanın) başlangıç baytı; index: 1'den başlayan sıra.
    energy_address: tüketim sayacı yapının dışındaysa onun adresi (yalnızca energy_suite).
    """
    fields, stride = (FIELDS, METER_STRIDE) if layout == "vmes" else (ENERGY_SUITE_FIELDS, ENERGY_SUITE_STRIDE)
    base = offset + (index - 1) * stride
    out = [(name, f"DB{db},{t}{base + o}" + (f".{bit}" if bit is not None else "")) for name, t, o, bit in fields]
    if layout == "energy_suite" and energy_address:
        out = [(name, energy_address if name == "e_active_import" else a) for name, a in out]
    return out
