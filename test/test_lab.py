# SPDX-License-Identifier: Apache-2.0
"""The editor must execute actual source and keep the peer independent."""
import json
import subprocess
import sys

import pytest
from tools.lab import ROOT, simulate
from tools.sensor_model import CASES

SOURCE = (ROOT / "examples/sensor.pe").read_text()


def test_edited_sensor():
    for attempts in (1, 2):
        source = SOURCE.replace("retry 2 tick", f"retry {attempts} tick")
        job = subprocess.run([sys.executable, "-m", "tools.lab", "worker"], check=True,
                             input=json.dumps(dict(source=source, case="retry")),
                             text=True, capture_output=True, cwd=ROOT)
        run = json.loads(job.stdout)
        assert run["result"] == ("E1" if attempts == 1 else "42")
        assert run["streams"][-1][-1] == 1
        assert run["program"]["source"] == source
        assert run["ticks"] > 1000


@pytest.mark.parametrize("case", ["bad_id", "scl_low", "recover", "nack"])
def test_lab_events(case):
    run = simulate(SOURCE, case)
    assert run["result"] == f"{CASES[case][0]:02X}"
    assert len(run["program"]["rows"]) == 193
    assert max(run["streams"][0][1::2]) < 193


def test_lab_rejects_invalid_edits():
    with pytest.raises(ValueError):
        simulate("broken", "ok")
    with pytest.raises(ValueError, match="Sensor rejected"):
        simulate(SOURCE.replace("load 0xa1", "load 0xa3"), "ok")
    with pytest.raises(ValueError, match="watchdog expired"):
        simulate(SOURCE.replace("180us", "60us"), "ok")


def test_lab_deadline_edit():
    original = simulate(SOURCE, "scl_low")
    edited = simulate(SOURCE.replace("180us", "90us"), "scl_low")
    assert original["result"] == edited["result"] == "E2"
    assert original["ticks"] - edited["ticks"] == 2 * 5400
    assert [label for _, label in edited["marks"]].count("Deadline") == 2
