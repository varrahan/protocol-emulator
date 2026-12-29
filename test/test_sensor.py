# SPDX-License-Identifier: Apache-2.0
import pytest
from pec import ROOT, assemble, compile_protocol
from tools.sensor_model import CASES, Sensor
from tools.simulator import Simulator


@pytest.fixture(scope="module")
def image():
    src = (ROOT / "examples/sensor.pe").read_text()
    return assemble(compile_protocol(src).assembly)


@pytest.mark.parametrize("case", CASES)
def test_sensor(image, case):
    sensor = Sensor(case)
    model = Simulator(image, pins=sensor.old)
    for _ in range(22000):
        model.step(sensor.resolve(model.oe, model.drive))
        if not model.running:
            break
    expected, attempts = CASES[case]
    assert model.done and not model.oe and not model.fault
    assert list(model.rx_fifo) == [expected]
    assert sensor.attempts == attempts and not sensor.stretch
    assert sensor.stops == attempts + int(case == "recover")
    assert sensor.pulses == {"recover": 4, "sda_low": 18}.get(case, 0)
