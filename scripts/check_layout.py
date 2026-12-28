# SPDX-License-Identifier: Apache-2.0
"""Check the final physical reports, including both rails after stripe extension."""
import csv
import json
import math
from pathlib import Path

from clock_inventory import inventory
from clock_trim import read_tree, verify
from hold_eco import check_eco
from margin_hold import TARGET_NS
from tie_groups import check_groups, check_spacers
from power_grid import check_grid_reports


def check_clock_buffers(run):
    """Independently reconstruct the allowed trim from the post-hold netlist."""
    original, = run.glob("*-project-routepruned/*.nl.v")
    trimmed, = run.glob("*-project-routeclocks/*.nl.v")
    tree = read_tree(trimmed.read_text())
    sizes = verify(read_tree(original.read_text()), tree)
    final, = (run / "final/nl").glob("*.nl.v")
    if read_tree(final.read_text()) != tree:
        raise ValueError("Unexpected clock tree changes during extracted hold repair")
    physical = inventory(run)["total"]
    for drive in (1, 2, 4, 8):
        if physical[f"x{drive}"] != sizes[f"buf_{drive}"]:
            raise ValueError(f"Clock tree x{drive} count differs between DEF and netlist")
    print(f"Verified clock trim and sink connections. {physical['x8']} x8, "
          f"{physical['x4']} x4, "
          f"{physical['x2']} x2, {physical['x1']} x1 clock buffers including dummy loads.")


run = Path("runs/wokwi")
config = json.loads((run / "resolved.json").read_text())
check_clock_buffers(run)
check_eco(run)
first, = run.glob("*-openroad-detailedrouting")
layout, = first.glob("*.def")
initial, = first.glob("*.nl.v")
final, = run.glob("final/nl/*.nl.v")
check_groups(layout, initial.read_text(), final.read_text())
filled, = run.glob("final/def/*.def")
check_spacers(layout, filled)
corners = config["STA_CORNERS"]
# Preserve the previous fast hold build (b98fc7d, ns) and require
# the fast corner to clear the new target, including endpoints outside
# the explicit enable and FIFO path groups.
minimum = {
    "nom_slow_1p08V_125C": {"setup": 1.977273, "hold": 0.713994},
    "nom_typ_1p20V_25C": {"setup": 6.808206, "hold": 0.366849},
    "nom_fast_1p32V_m40C": {"setup": 8.937719, "hold": TARGET_NS},
}
if missing := minimum.keys() - set(corners):
    raise SystemExit(f"Missing required IHP corners: {missing}")
if not 0 < float(config["CLOCK_PERIOD"]) <= 1000 / 60:
    raise SystemExit("Layout must target at least 60 MHz")
if not config["ERROR_ON_PDN_VIOLATIONS"]:
    raise SystemExit("Power-grid violation enforcement disabled")

with (run / "final/metrics.csv").open() as f:
    metrics = dict(csv.reader(f))
check_grid_reports(run, metrics)

electrical = (
    "design__max_slew_violation__count", "design__max_cap_violation__count",
    "design__max_fanout_violation__count", "timing__unannotated_net_filtered__count",
    "timing__setup_vio__count", "timing__hold_vio__count",
)
for name in (
    "route__drc_errors", "antenna__violating__nets", "antenna__violating__pins",
    "magic__illegal_overlap__count", "design__lvs_error__count",
    "design__disconnected_pin__count", *electrical,
):
    if int(metrics[name]) != 0:
        raise SystemExit(f"{name} = {metrics[name]}")
if int(metrics["design__instance__count__macros"]) != 4:
    raise SystemExit("Expected four SRAM banks")

sta, = run.glob("*-openroad-stapostpnr")
for corner in corners:
    sdc = (sta / corner / "resolved.sdc").read_text()
    # The final extracted run must use the actual target, not a stale clock.
    period = next(line for line in sdc.splitlines() if line.startswith("create_clock "))
    if not math.isclose(float(period.split("-period ")[1].split()[0]),
                        float(config["CLOCK_PERIOD"]), abs_tol=0.00005):
        raise SystemExit(f"{corner} clock differs from the configured period")
    suffix = f"__corner:{corner}"
    for name in electrical:
        if int(metrics[name + suffix]) != 0:
            raise SystemExit(f"{corner} {name} = {metrics[name + suffix]}")
    for test in ("setup", "hold"):
        value = float(metrics[f"timing__{test}__ws" + suffix])
        floor = minimum.get(corner, {}).get(test, 0)
        if not math.isfinite(value) or value < floor:
            raise SystemExit(f"{corner} {test} slack {value} ns below {floor} ns")
        print(f"{corner} worst {test} slack = {value:.4f} ns")
print("Both rails connected. Routing, antenna, overlap, LVS and timing checks passed.")
print("Run make precheck for full KLayout DRC.")
