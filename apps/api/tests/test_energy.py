import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from mes_api.energy import FIELDS, METER_STRIDE, meter_addresses
from mes_api.flows.generator import MeterSpec, build_managed_flows, energy_tab_id
from mes_api.plc import parse_s7_address
from mes_api.routers.energy import meter_state

_candidates = [Path(os.environ["PLC_VECTORS"]).with_name("energy.json") if os.environ.get("PLC_VECTORS") else None,
               Path(__file__).parents[3] / "packages/contracts/test-vectors/energy.json" if len(Path(__file__).parents) > 3 else None]
VECTORS = next((p for p in _candidates if p and p.is_file()), None)


@pytest.mark.skipif(VECTORS is None, reason="test-vectors/energy.json bulunamadı")
def test_layout_matches_shared_vector():
    v = json.loads(VECTORS.read_text(encoding="utf-8"))
    assert v["stride"] == METER_STRIDE
    assert [(f["key"], f["type"], f["offset"]) for f in v["fields"]] == [
        (n, t, f"{o}.{b}" if b is not None else str(o)) for n, t, o, b in FIELDS]


def test_addresses_are_valid_and_indexed():
    first, second = dict(meter_addresses(100, 1)), dict(meter_addresses(100, 2))
    assert first["comm_ok"] == "DB100,X0.0" and first["p_total"] == "DB100,REAL56"
    assert second["e_active_import"] == "DB100,DWORD280"
    for a in dict(meter_addresses(1, 409)).values():
        parse_s7_address(a)


def meter(code: str, edge: str = "edge-01", site: int = 1) -> MeterSpec:
    return MeterSpec(code=code, name=code, site_id=site, site_slug=f"f{site}", site_name=f"F{site}", edge=edge, host="10.0.0.1", port=102, rack=0, slot=1,
                     poll_ms=5000, db_number=100, meter_index=1)


def test_energy_flow_per_site_and_edge():
    nodes = build_managed_flows([], "edge-01", meters=[meter("a"), meter("b"), meter("c", site=2), meter("d", edge="x")])
    assert {energy_tab_id(1), energy_tab_id(2)} <= {n["id"] for n in nodes if n["type"] == "tab"}
    assert len([n for n in nodes if n["type"] == "s7 endpoint"]) == 3
    ids = [n["id"] for n in nodes]
    assert len(ids) == len(set(ids))
    funcs = " ".join(n["func"] for n in nodes if n["type"] == "function")
    assert '"f1/_meter/a/telemetry"' in funcs and '"f2/_meter/c/telemetry"' in funcs and "/_meter/d/" not in funcs
    # topic değişince (fabrika kısa adı) retained status yeniden yayınlanır
    assert '"online:f1/_meter/a/status"' in funcs
    assert "machine_code" not in funcs


def test_without_meters_there_is_no_energy_tab():
    assert not [n for n in build_managed_flows([], "edge-01") if str(n["id"]).startswith("mes-energy")]


NOW = datetime(2026, 12, 25, 12)


@pytest.mark.parametrize("args,expected", [
    ((False, 5000, True, True, NOW, NOW), "inactive"),
    ((True, 5000, None, None, None, None), "no_data"),
    ((True, 5000, False, True, NOW, NOW), "plc_offline"),
    ((True, 5000, True, True, NOW - timedelta(seconds=31), NOW), "plc_offline"),
    ((True, 60000, True, True, NOW - timedelta(seconds=170), NOW), "ok"),
    ((True, 5000, True, False, NOW, NOW), "comm_error"),
    ((True, 5000, True, True, NOW, NOW - timedelta(minutes=3)), "stale"),
    ((True, 5000, True, True, NOW, NOW - timedelta(minutes=1)), "ok"),
])
def test_meter_state(args, expected):
    assert meter_state(*args, NOW) == expected


def test_meter_state_off_only_replaces_comm_error():
    assert meter_state(True, 5000, True, False, NOW, None, NOW, zero_means_off=True) == "off"
    assert meter_state(True, 5000, False, False, NOW, None, NOW, zero_means_off=True) == "plc_offline"
    assert meter_state(True, 5000, True, True, NOW, NOW, NOW, zero_means_off=True) == "ok"


def suite(**kw) -> MeterSpec:
    return MeterSpec(**{**meter("s").__dict__, "db_number": 120, "db_offset": 2408, "layout": "energy_suite",
                        "energy_unit": "Wh", "power_unit": "W", **kw})


def test_energy_suite_addresses_match_plc():
    """Ofsetler sahadaki DB_AXIS_PARAMETRE_READ (DB120) ile aynı: yapı 2408'den başlar."""
    a = {t.name: t.address for t in suite().tags}
    assert a["u_l1n"] == "DB120,REAL2408" and a["u_l31"] == "DB120,REAL2428"
    assert a["i_l1"] == "DB120,REAL2432" and a["frequency"] == "DB120,REAL2444"
    assert a["s_l1"] == "DB120,REAL2464" and a["s_total"] == "DB120,REAL2476"
    assert a["p_l1"] == "DB120,REAL2480" and a["p_total"] == "DB120,REAL2492"
    assert a["q_l1"] == "DB120,REAL2496" and a["q_total"] == "DB120,REAL2508"
    assert a["e_active_import"] == "DB120,LREAL2520" and a["e_reactive_q1"] == "DB120,LREAL2528" and a["status"] == "DB120,WORD2536"
    other = {t.name: t.address for t in suite(db_number=5000, db_offset=0, energy_address="DB5000,LREAL130").tags}
    assert other["p_total"] == "DB5000,REAL84" and other["e_active_import"] == "DB5000,LREAL130"


def test_offset_applies_to_vmes_layout():
    assert dict(meter_addresses(5000, 2, 400))["p_total"] == "DB5000,REAL616"


def _func(m: MeterSpec) -> str:
    return next(n["func"] for n in build_managed_flows([], "edge-01", meters=[m]) if n["type"] == "function" and n["name"].endswith("telemetry"))


def test_energy_suite_function_units_and_status():
    f = _func(suite())
    assert "const POWER = 1;" in f and "const ENERGY = 0.1;" in f and "const STATUS_OK = null;" in f
    f = _func(suite(energy_unit="kWh", power_unit="kW", status_ok=0))
    assert "const POWER = 1000;" in f and "const ENERGY = 100;" in f and "const STATUS_OK = 0;" in f
    vmes = _func(meter("a"))
    assert "STATUS_OK" not in vmes and "LREAL" not in vmes
