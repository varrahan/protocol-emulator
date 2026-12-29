# SPDX-License-Identifier: Apache-2.0
"""Negative controls for the extracted clock-edge audit."""
import pytest

from scripts.setup_paths import (EDGES, OUTPUTS, SNI_PORTS, check_sdc, check_setup_margins,
                                 classify, compare_setup, endpoints, parse, replay)

FALLING = {f"sni{i}/D" for i in range(4)}
RETURN = {"host0/D", "host1/D"}
RISING = OUTPUTS | RETURN
CAPTURES = [RISING, FALLING, SNI_PORTS | RETURN, FALLING]


def report():
    lines = ["worst slack min 0.213854", "worst slack max 0.768551"]
    for edge, pins in zip(EDGES, CAPTURES):
        lines.append("SETUP " + edge)
        for pin in sorted(pins):
            slack = 0.768551 if edge == "rise fall" else 9.25
            lines.append(f"{pin} (cell) 11.000000 1.750000 {slack:.6f} (MET)")
    return "\n".join(lines + ["END SETUP", ""])


def read(text):
    return classify(parse(text, RISING, FALLING, 0.76855058, 0.2138537))


def test_shared_pads_are_checked_twice():
    paths = read(report())
    assert set(paths["rise-rise shared ports"]) == set(paths["fall-rise shared ports"]) == SNI_PORTS
    assert set(paths["rise-rise core and other ports"]) == RISING - SNI_PORTS
    assert set(paths["fall-rise interface"]) == RETURN
    assert set(paths["fall-fall SNI"]) == set(paths["rise-fall SNI"]) == FALLING
    assert sum(map(len, paths.values())) == sum(map(len, CAPTURES))


def test_opposite_edge_does_not_hide_full_cycle_loss():
    paths = read(report())
    paths["fall-rise shared ports"]["uio_out[6]"] = 0.9
    paths["rise-rise shared ports"]["uio_out[6]"] = 6.63
    checks = list(compare_setup(paths, 6.81, 0.7))
    assert len(checks) == 6
    assert [(pin, slack) for _, pin, slack, floor in checks if slack < floor] == [
        ("uio_out[6]", 6.63)]
    assert {name for name, _, _, limit in checks if limit == 6.81} == {
        "rise-rise core and other ports", "rise-rise shared ports", "fall-fall SNI"}
    paths["fall-rise shared ports"]["uio_out[6]"] = 0.69
    assert sum(s < f for _, _, s, f in compare_setup(paths, 6.81, 0.7)) == 2


@pytest.mark.parametrize(("corner", "full", "half"), [
    ("nom_slow_1p08V_125C", 1.977273, 0.592040),
    ("nom_typ_1p20V_25C", 6.808206, 2.246301),
    ("nom_fast_1p32V_m40C", 8.937719, 3.050837),
])
def test_release_floors_by_clock_edge(corner, full, half, capsys):
    paths = classify({edge: dict.fromkeys(pins, floor)
                      for edge, pins, floor in zip(EDGES, CAPTURES, [full, half, half, full])})
    # The global minimum belongs to the opposite-edge group. A negative
    # delta against the old unrestricted floor must still appear in the log.
    assert check_setup_margins(corner, paths, half) == []
    assert "historical global setup delta -" in capsys.readouterr().out
    for name, group in paths.items():
        pin = min(group)
        group[pin] -= 0.001
        worst = min(half, group[pin])
        errors = check_setup_margins(corner, paths, worst)
        assert any(f"{name} {pin} setup" in error for error in errors)
        group[pin] = round(group[pin] + 0.001, 6)


@pytest.mark.parametrize("worst", [2.245301, float("nan"), float("inf")])
def test_design_wide_revision_6_floor_is_independent(worst):
    paths = read(report())
    paths["rise-fall SNI"] = dict.fromkeys(FALLING, 3.0)
    failures = check_setup_margins("nom_typ_1p20V_25C", paths, worst)
    assert len(failures) == 1 and "global setup" in failures[0]


@pytest.mark.parametrize(("before", "after"), [
    ("END SETUP", ""),
    ("SETUP fall fall", "SETUP rise fall"),
    ("0.768551 (MET)", "-0.001 (VIOLATED)"),
    ("0.768551 (MET)", "nan (MET)"),
    ("9.250000 (MET)", "0.501000 (MET)"),
    ("max 0.768551", "max 0.800000"),
    ("min 0.213854", "min 0.100000"),
    ("uio_out[5]", "uio_out[4]"),
    ("uio_oe[6]", "another_pin"),
    ("sni3/D", "bad/D"),
    ("SETUP fall rise\nhost0/D", "SETUP fall rise\nbad/D"),
    ("SETUP rise rise", "Warning: input issue\nSETUP rise rise"),
])
def test_bad_report_is_rejected(before, after):
    altered = report().replace(before, after, 1)
    assert altered != report()
    with pytest.raises(ValueError):
        read(altered)


def test_sdc_change_and_missing_register_are_rejected():
    with pytest.raises(ValueError, match="SDC"):
        check_sdc("create_clock -period 17 clk\n")
    with pytest.raises(ValueError, match="Missing SNI"):
        endpoints({})


def test_missing_corner_is_rejected_before_running_sta(tmp_path):
    with pytest.raises(ValueError, match="Missing required"):
        replay(tmp_path, {"STA_CORNERS": ["nom_typ_1p20V_25C"]}, {})
