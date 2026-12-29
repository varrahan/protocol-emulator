# SPDX-License-Identifier: Apache-2.0
"""Connectivity must be positively verified after extension and again after fill."""
import pytest

from scripts.power_grid import INITIAL, METRIC, RAILS, check_grid_reports, check_power_pins, grid_metrics


GOOD = "".join(f"[INFO PSM-0040] All shapes on net {rail} are connected.\n" for rail in RAILS)


@pytest.mark.parametrize("rail", RAILS)
def test_grid_requires_both_nets(tmp_path, rail):
    log = tmp_path / "check.log"
    log.write_text("".join(line for line in GOOD.splitlines(True) if rail not in line))
    with pytest.raises(ValueError, match=rail):
        grid_metrics(log)
    log.write_text(GOOD + "[ERROR PSM-0025] No nodes found\n")
    with pytest.raises(ValueError):
        grid_metrics(log)
    log.write_text(GOOD)
    report = tmp_path / f"{rail}-grid-errors.rpt"
    report.write_text("violation type: Unconnected shape\nbbox = (0, 0) - (1, 1)\n")
    with pytest.raises(ValueError, match="1 markers"):
        grid_metrics(log)


def test_grid_preserves_original_counts(tmp_path):
    log = tmp_path / "check.log"
    log.write_text(GOOD)
    assert grid_metrics(log, {}) == grid_metrics(log)
    for counts in ({METRIC: 0}, {METRIC: 276, METRIC + "__net:VPWR": 276},
                   {METRIC: 424, METRIC + "__net:VPWR": 276, METRIC + "__net:VGND": 148}):
        after = grid_metrics(log, counts)
        saved = {key.replace(METRIC, INITIAL): value for key, value in counts.items()}
        assert after == {**grid_metrics(log), **saved}
        assert grid_metrics(log, after) == after


def test_grid_checks_both_stages_and_aggregate(tmp_path):
    metrics = {METRIC: 0, METRIC + "__net:VPWR": 0, METRIC + "__net:VGND": 0}
    logs = []
    for i, name in enumerate(("checkextendedgrid", "checkroutedgrid")):
        step = tmp_path / f"{i}-project-{name}"
        step.mkdir()
        log = step / f"project-{name}.log"
        log.write_text(GOOD)
        assert grid_metrics(log) == metrics
        logs.append(log)
    ir = tmp_path / "3-openroad-irdropreport"
    ir.mkdir()
    logs.append(ir / "irdrop.rpt")
    logs[-1].write_text(GOOD)
    check_grid_reports(tmp_path, metrics)
    logs[-1].write_text(GOOD + "[ERROR PSM-0025] No nodes found\n")
    with pytest.raises(ValueError):
        check_grid_reports(tmp_path, metrics)
    logs[-1].write_text(GOOD)
    for key in metrics:
        with pytest.raises(ValueError, match="disagrees"):
            check_grid_reports(tmp_path, {**metrics, key: 1})
    for log in logs:
        log.write_text("")
        with pytest.raises(ValueError):
            check_grid_reports(tmp_path, metrics)
        log.write_text(GOOD)


def test_powered_instances():
    text = " inout VPWR;\n inout VGND;\n"
    for i in range(40):
        text += f" sg13cmos5l_lgcp_1 gate{i} (.VDD(VPWR), .VSS(VGND));\n"
    for i in range(2):
        text += f" sg13cmos5l_mux2_2 \\lane{i}.sni_oe_mux  (.VSS(VGND),\n .VDD(VPWR));\n"
        for bank in ("lo", "hi"):
            text += (f" RM_IHPSG13_1P_256x32_c2_bm_bist \\lane{i}.sram_{bank} "
                     "(.\\VDD! (VPWR), .\\VDDARRAY! (VPWR), .\\VSS! (VGND));\n")
    check_power_pins(text)
    for broken in (
        text.replace("inout VGND;", ""),
        text.replace(".VDD(VPWR)", ".VDD(VGND)", 1),
        text.replace(".VSS(VGND),\n", "", 1),
        text.replace(".\\VDDARRAY! (VPWR)", ".\\VDDARRAY! ()", 1),
        text.replace("lane0.sni_oe_mux", "lane0.other"),
        text.replace("gate1 ", "gate0 "),
    ):
        with pytest.raises(ValueError):
            check_power_pins(broken)
