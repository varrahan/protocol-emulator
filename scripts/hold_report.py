#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Attribute each routed hold repair once per corner to its tightest min path.

Use 'make hold-report' from the project root. A cell can protect multiple
endpoints and several cells can protect the same path. Cell counts are
therefore distinct from endpoint counts or the effect of removing a cell.
"""
from collections import Counter
import csv
import json
import math
import os
from pathlib import Path
import re
import subprocess

from check_clocks import at_corner
from hold_eco import selected


# OpenSTA full_clock, -fields input_pin, -digits 6. Separate cell delay
# from the preceding interconnect by retaining both A and X on each buffer.
POINT = re.compile(r"^ +([-\d.]+) +([-\d.]+) [v^] (\S+)/(\S+) \((\S+)\)", re.M)
FLOP = re.compile(r"\bsg13cmos5l_dfrbpq_\d+ (\S+) \([^;]*?\.Q\((\S+?)\s*\)")
HOLD = re.compile(r"\bsg13cmos5l_(?:dlygate\w+|buf_\d+)\s+(hold\w+)\s+\(")


def clock_branch(points):
    return next((inst for _, _, inst, pin, _ in reversed(points) if pin == "GCLK"), "always_on")


def repair_stages(run, netlist):
    def instances(pattern):
        path, = run.glob(pattern + "/*.nl.v")
        return set(HOLD.findall(path.read_text()))

    cts = instances("*-openroad-resizertimingpostcts")
    grt = instances("*-openroad-resizertimingpostgrt")
    final = set(HOLD.findall(netlist))
    removed = selected(run) if list(run.glob("*-project-prunehold")) else set()
    if not final or not cts <= grt or not removed <= grt or grt - final != removed:
        raise ValueError("Expected preserved hold instance names across repair checkpoints")
    return {name: "post_cts" if name in cts else "post_grt" if name in grt else "local"
            for name in final}


def attribute(block, regs, stages):
    cell = block.split("/", 1)[0]
    if block.count("Startpoint: ") != 1:
        raise ValueError(f"Expected one min path through {cell}")
    launch, required = block.split("data arrival time", 1)
    points = POINT.findall(launch)
    capture = POINT.findall(required)
    start = re.search(r"Startpoint: (\S+)", launch)[1]
    end = re.search(r"Endpoint: (\S+)", launch)[1]
    external = "(input port clocked by " in launch
    if (not external and start not in regs) or points[-1][2] != end or capture[-1][2] != end:
        raise ValueError(f"Unexpected endpoints on {cell}: {start} -> {end}")
    if external:
        # The input delay is specified relative to the port clock. There
        # is no launching register, so clock-to-Q does not apply.
        data = points
        src = "input_port"
        launch_time = float(re.search(r"([-\d.]+) +clock network delay", launch)[1])
    else:
        clk = next(i for i, point in enumerate(points) if point[2:4] == (start, "CLK"))
        data = points[clk + 1:]
        src = clock_branch(points[:clk])
        launch_time = float(points[clk][1])
    dst = clock_branch(capture)
    if end.endswith((".sram", ".sram_lo", ".sram_hi")):
        kind = "sram_input"
    elif "clock gating-check" in launch:
        kind = "gate_enable"
    elif end not in regs:
        raise ValueError(f"Unrecognized endpoint {end}")
    elif external:
        kind = "input_port"
    elif start == end:
        kind = "feedback"
    elif src == dst:
        kind = "same_branch"
    else:
        kind = "different_branch"
    pads = {inst: float(delay) for delay, _, inst, pin, _ in data if pin == "X" and inst in stages}
    logic = [master.removeprefix("sg13cmos5l_") for _, _, inst, pin, master in data[:-1]
             if inst != start and pin in {"X", "Y", "Z"} and inst not in pads]
    crpr = float(re.search(r"([-\d.]+) +[-\d.]+ +clock reconvergence pessimism", required)[1])
    library = float(re.search(r"([-\d.]+) +[-\d.]+ +library hold time", required)[1])
    slack = float(re.search(r"([-\d.]+) +slack \((?:MET|VIOLATED)\)", required)[1])
    skew = float(capture[-1][1]) - launch_time + crpr
    return dict(cell=cell, inserted=stages[cell], kind=kind, launch_branch=src, capture_branch=dst,
                source=regs.get(start, start), destination=regs.get(end, end + "/" + points[-1][3]),
                startpoint=start, endpoint=end + "/" + points[-1][3],
                slack_ns=slack, cell_delay_ns=pads[cell], clock_to_q_ns=None if external else float(data[0][0]),
                residual_skew_ns=round(skew, 6), library_hold_ns=library,
                path_repairs=" ".join(pads), data_logic=" ".join(logic))


def main():
    run = Path(os.environ.get("RUN", "runs/wokwi")).resolve()
    out = Path(os.environ.get("HOLD_OUT", "test/output/holds"))
    out.mkdir(exist_ok=True, parents=True)
    config = json.loads((run / "resolved.json").read_text())
    sram, = config["MACROS"].values()
    nl, = (run / "final/nl").glob("*.nl.v")
    spef, = (run / "final/spef/nom").glob("*.spef")
    sta, = run.glob("*-openroad-stapostpnr")
    with (run / "final/metrics.csv").open() as f:
        metrics = dict(csv.reader(f))
    text = nl.read_text().replace("\\", "")
    regs = dict(FLOP.findall(text))
    stages = repair_stages(run, text)
    print("Repair stages", Counter(stages.values()))
    by_cell = {name: [] for name in stages}
    for corner in config["STA_CORNERS"]:
        env = dict(os.environ, CELLS=at_corner(config["CELL_LIBS"], corner),
                   MEMORY=at_corner(sram["lib"], corner), NETLIST=str(nl),
                   PARASITICS=str(spef), CONSTRAINTS=str(sta / corner / "resolved.sdc"))
        path = out / (corner + ".rpt")
        with path.open("w") as log:
            subprocess.run(["bash", "scripts/eda.sh", "sta", "-no_init", "-exit",
                            "scripts/hold_paths.tcl"], env=env, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        report = path.read_text()
        measured = float(re.search(r"worst slack min ([-\d.]+)", report)[1])
        reference = float(metrics["timing__hold__ws__corner:" + corner])
        if "Error:" in report or not math.isclose(measured, reference, abs_tol=1e-6):
            raise ValueError(f"STA mismatch in {path}")
        rows = [attribute(block, regs, stages) for block in report.split("PROBE ")[1:]]
        if Counter(r["cell"] for r in rows) != Counter(stages.keys()):
            raise ValueError(f"Incomplete repair coverage in {path}")
        for row in rows:
            by_cell[row["cell"]].append(dict(corner=corner, **row))
        print(corner, Counter(r["kind"] for r in rows))
    # The tightest corner can differ for each repair. Preserve all paths
    # in the raw reports and emit one controlling row per physical cell.
    limiting = [min(rows, key=lambda r: r["slack_ns"]) for rows in by_cell.values()]
    with (out / "hold_cells.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=limiting[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(limiting, key=lambda r: (r["slack_ns"], r["cell"])))
    print("Limiting corners", Counter(r["corner"] for r in limiting))
    print("Limiting paths", Counter(r["kind"] for r in limiting))


if __name__ == "__main__":
    main()
