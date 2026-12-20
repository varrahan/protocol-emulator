# SPDX-License-Identifier: Apache-2.0
"""Check every IHP clock gate at each extracted corner, including gating hold."""
import fnmatch
import json
import math
import os
from pathlib import Path
import re
import subprocess


def at_corner(table, corner):
    path, = [f for k, paths in table.items() if fnmatch.fnmatchcase(corner, k) for f in paths]
    return path


def check(run):
    run = run.resolve()
    config = json.loads((run / "resolved.json").read_text())
    sram, = config["MACROS"].values()
    netlist, = (run / "final/nl").glob("*.nl.v")
    parasitics, = (run / "final/spef/nom").glob("*.spef")
    sta, = run.glob("*-openroad-stapostpnr")
    gates = set(re.findall(r"\bsg13cmos5l_lgcp_1\s+\\?(\S+)\s+\(", netlist.read_text()))
    required = {f"lane{n}.{gate}" for n in range(2) for gate in (
        "loader_gate", "context_gate", "exec_gate", "timing_gate",
        "txq.store_gate", "rxq.store_gate", "watchdog_gate",
    )}
    if required - gates:
        raise SystemExit(f"Missing integrated clock gates {sorted(required - gates)}")
    out = run / "clock-checks"
    out.mkdir(exist_ok=True)
    for corner in config["STA_CORNERS"]:
        env = dict(os.environ, NETLIST=str(netlist), PARASITICS=str(parasitics),
                   CONSTRAINTS=str(sta / corner / "resolved.sdc"),
                   CELLS=at_corner(config["CELL_LIBS"], corner),
                   MEMORY=at_corner(sram["lib"], corner))
        report = out / (corner + ".rpt")
        with report.open("w") as log:
            subprocess.run(["bash", "scripts/eda.sh", "sta", "-no_init", "-exit",
                            "scripts/clock_checks.tcl"], env=env, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        text = report.read_text()
        if "VIOLATED" in text or "Error:" in text:
            raise SystemExit(f"Clock checks failed in {report}")
        paths = {"min": {}, "max": {}}
        for block in text.split("Endpoint: ")[1:]:
            name = block.split()[0]
            if "clock gating-check" not in block:
                raise SystemExit(f"{name} is missing gating checks")
            kind = re.search(r"Path Type: (min|max)", block)[1]
            value = float(re.search(r"([-0-9.]+)\s+slack \(MET\)", block)[1])
            if not math.isfinite(value) or value < 0:
                raise SystemExit(f"Bad gate slack in {report}")
            paths[kind][name] = value
        for kind, endpoints in paths.items():
            if set(endpoints) != gates:
                raise SystemExit(f"{corner} {kind} gate mismatch {set(endpoints) ^ gates}")
            print(f"{corner} {len(gates)} gates, worst {kind} slack {min(endpoints.values()):.4f} ns")


if __name__ == "__main__":
    check(Path(os.environ.get("RUN", "runs/wokwi")))
