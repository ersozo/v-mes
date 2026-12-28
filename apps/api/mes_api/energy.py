"""DB_Energy düzeni (docs/plc/EnergyMeter.scl). packages/contracts/test-vectors/energy.json ile aynı olmalıdır."""

from __future__ import annotations

METER_STRIDE = 160   # analizör başına bayt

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


def meter_addresses(db: int, index: int) -> list[tuple[str, str]]:
    """Analizörün (1'den başlayan sıra) alanlarının S7 adresleri: [(ad, "DB100,REAL8"), …]"""
    base = (index - 1) * METER_STRIDE
    return [(name, f"DB{db},{t}{base + offset}" + (f".{bit}" if bit is not None else "")) for name, t, offset, bit in FIELDS]
