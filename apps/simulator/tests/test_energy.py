import random

import snap7
from snap7 import util

from simulator.energy import EnergyConfig, EnergyModel
from simulator.main import SimulatedPlc
from simulator.model import MachineConfig, MachineModel
from test_s7_roundtrip import free_port


def model(**kw) -> EnergyModel:
    return EnergyModel(EnergyConfig(**kw), random.Random(1))


def test_energy_counts_in_hundredths_of_kwh():
    m, db = model(idle_kw=100, running_kw=100, initial_kwh=10), bytearray(160)
    m.step(3600, running=True)
    m.write_db(db)
    assert util.get_udint(db, 120) == 11_000
    assert util.get_bool(db, 0, 0) and util.get_bool(db, 0, 1)
    assert abs(util.get_real(db, 56) - 100_000) < 2_100      # p_total, W
    assert abs(util.get_real(db, 116) - 50) < 0.1            # frekans son REAL


def test_comm_error_keeps_last_values():
    m, db = model(idle_kw=100, running_kw=100, initial_kwh=10), bytearray(160)
    m.write_db(db)
    m.comm_error(60)
    m.step(30, running=True)
    m.write_db(db)
    assert not util.get_bool(db, 0, 0)
    assert util.get_word(db, 2) != 0
    assert util.get_udint(db, 120) == 1000 and util.get_udint(db, 4) == 1
    m.step(31, running=True)
    m.write_db(db)
    assert util.get_bool(db, 0, 0) and util.get_udint(db, 120) > 1000


def test_client_reads_energy_db_next_to_db1():
    port = free_port()
    cfg = MachineConfig(code="m", port=port, ideal_cycle_seconds=1, mtbf_minutes=0, micro_stops_per_hour=0, initial_count=500)
    plc = SimulatedPlc(MachineModel(cfg, random.Random(1)), model(initial_kwh=1234))
    plc.start_server()
    try:
        plc.tick(0.1)
        client = snap7.Client()
        client.connect("127.0.0.1", 0, 1, port)
        assert util.get_dint(client.db_read(1, 0, 4), 0) >= 500
        assert util.get_udint(client.db_read(100, 0, 160), 120) == 123_400
        client.disconnect()
    finally:
        plc.stop_server()
