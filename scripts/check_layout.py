# SPDX-License-Identifier: Apache-2.0
"""Check the final physical reports, including both rails after stripe extension."""
import csv
import json
import math
import os
from pathlib import Path

from clock_inventory import inventory
from active_clock import verify_compact, verify_connectivity
from clock_trim import read_tree, verify, verify_signal_sizes
from hold_eco import check_eco
from margin_hold import TARGET_NS
from tie_groups import check_groups, check_spacers
from power_grid import check_grid_reports, check_power_pins
from setup_paths import check_setup_margins, replay


def check_clock_buffers(run):
    """Independently reconstruct the allowed trim from the post-hold netlist."""
    original, = run.glob("*-project-routepruned/*.nl.v")
    trimmed, = run.glob("*-project-routeclocks/*.nl.v")
    tree = read_tree(trimmed.read_text())
    verify(read_tree(original.read_text()), tree)
    verify_signal_sizes(original.read_text(), trimmed.read_text())
    routed, = run.glob("*-project-routecore/*.nl.v")
    compacted = read_tree(routed.read_text())
    sizes = verify_compact(tree, compacted)
    verify_connectivity(trimmed.read_text(), routed.read_text())
    final, = (run / "final/nl").glob("*.nl.v")
    if read_tree(final.read_text()) != compacted:
        raise ValueError("Unexpected clock tree changes during extracted hold repair")
    physical = inventory(run)["total"]
    for drive in (1, 2, 4, 8):
        if physical[f"x{drive}"] != sizes[f"buf_{drive}"]:
            raise ValueError(f"Clock tree x{drive} count differs between DEF and netlist")
    print(f"Verified clock trim and sink connections. {physical['x8']} x8, "
          f"{physical['x4']} x4, "
          f"{physical['x2']} x2, {physical['x1']} x1 clock buffers including dummy loads.")


run = Path(os.environ.get("RUN", "runs/wokwi"))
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
# Design-wide hold floors in ns, independent of setup path class.
# First the pre-SNI limits with the 200 ps fast target, then initial R6.
hold_floors = {
    "nom_slow_1p08V_125C": (0.713994, 0.759941),
    "nom_typ_1p20V_25C": (0.366849, 0.429572),
    "nom_fast_1p32V_m40C": (TARGET_NS, 0.206901),
}
if missing := hold_floors.keys() - set(corners):
    raise SystemExit(f"Missing required IHP corners: {missing}")
if unknown := set(corners) - hold_floors.keys():
    raise SystemExit(f"Missing timing floors for IHP corners: {unknown}")
if not 0 < float(config["CLOCK_PERIOD"]) <= 1000 / 60:
    raise SystemExit("Layout must target at least 60 MHz")
if not config["ERROR_ON_PDN_VIOLATIONS"]:
    raise SystemExit("Power-grid violation enforcement disabled")

with (run / "final/metrics.csv").open() as f:
    metrics = dict(csv.reader(f))
check_grid_reports(run, metrics)
powered, = run.glob("final/pnl/*.pnl.v")
check_power_pins(powered.read_text())
print("Verified supply pins on 40 clock gates, two SNI muxes and four SRAMs.")

electrical = (
    "design__max_slew_violation__count", "design__max_cap_violation__count",
    "design__max_fanout_violation__count", "timing__unannotated_net_filtered__count",
    "timing__setup_vio__count", "timing__hold_vio__count",
)
for name in (
    "design__lint_error__count", "design__lint_warning__count",
    "route__drc_errors", "antenna__violating__nets", "antenna__violating__pins",
    "magic__illegal_overlap__count", "design__lvs_error__count",
    "design__disconnected_pin__count", *electrical,
):
    if int(metrics[name]) != 0:
        raise SystemExit(f"{name} = {metrics[name]}")
if int(metrics["design__instance__count__macros"]) != 4:
    raise SystemExit("Expected four SRAM banks")

sta, = run.glob("*-openroad-stapostpnr")
setup_paths = replay(run, config, metrics)
failed_margins = []
for corner in corners:
    sdc = (sta / corner / "resolved.sdc").read_text()
    # The final extracted run must use the actual target, not a stale clock.
    period = next(line for line in sdc.splitlines() if line.startswith("create_clock "))
    if not math.isclose(float(period.split("-period ")[1].split()[0]),
                        float(config["CLOCK_PERIOD"]), abs_tol=0.00005):
        raise SystemExit(f"{corner} clock differs from the configured period")
    suffix = f"__corner:{corner}"
    failed_margins.extend(check_setup_margins(
        corner, setup_paths[corner], float(metrics["timing__setup__ws" + suffix])))
    for name in electrical:
        if int(metrics[name + suffix]) != 0:
            raise SystemExit(f"{corner} {name} = {metrics[name + suffix]}")
    hold = float(metrics["timing__hold__ws" + suffix])
    floor, baseline = hold_floors[corner]
    if not math.isfinite(hold) or hold < floor:
        failed_margins.append(f"{corner} hold slack {hold} ns below {floor} ns")
    if round(hold, 6) < baseline:
        failed_margins.append(f"{corner} hold below initial Revision 6 {baseline} ns")
    print(f"{corner} worst hold slack = {hold:.6f} ns (initial R6 {baseline:.6f} ns)")
if failed_margins:
    raise SystemExit("\n".join(failed_margins))
print("Both rails connected. Routing, antenna, overlap, LVS and timing checks passed.")
print("Run make precheck for full KLayout DRC.")
