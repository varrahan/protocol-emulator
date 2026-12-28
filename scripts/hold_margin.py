# SPDX-License-Identifier: Apache-2.0
"""Select local data delays from the extracted, trimmed-clock route."""
from concurrent.futures import ThreadPoolExecutor
import csv
import math
import os
from pathlib import Path
import re
import subprocess

from scripts.check_clocks import at_corner
from scripts.hold_eco import GUARD_NS


def endpoints(text):
    if "Error:" in text or "Warning:" in text:
        raise ValueError("Unclean post-trim timing probe")
    tables = []
    for mode in ("min", "max"):
        report = text.split(f"BEGIN {mode}\n", 1)[1].split(f"END {mode}\n")
        if len(report) != 2:
            raise ValueError("Incomplete post-trim timing probe")
        table = {}
        for line in report[0].splitlines():
            if line.endswith(("(MET)", "(VIOLATED)")):
                fields = line.split()
                name, slack = fields[0], float(fields[-2])
                if name in table or not math.isfinite(slack):
                    raise ValueError(f"Invalid margin for {name}")
                table[name] = slack
        tables.append(table)
    if not tables[0] or tables[0].keys() != tables[1].keys():
        raise ValueError("Mismatched hold and setup endpoints")
    return tables


def candidates(reports):
    """Allow 10 ps for incremental rerouting above the final 110 ps guard."""
    if len(reports) != 3 or len({frozenset(h) for h, _ in reports}) != 1:
        raise ValueError("Need the same endpoints from three corners")
    for pin in sorted(reports[0][0]):
        hold = min(h[pin] for h, _ in reports)
        if hold >= GUARD_NS + 0.010:
            continue
        setup = min(s[pin] for _, s in reports)
        # Stay off clock/control nets and leave ample room for the slow delay arc.
        if not re.fullmatch(r"\S+/(D|A_DIN\[\d+\])", pin) or setup < 2.0:
            raise ValueError(f"Review short path {pin}, hold {hold}, setup {setup} ns")
        yield pin, hold, setup


def select_margin(out, corners, libs, memory, netlist, spef, layout):
    def measure(corner):
        env = dict(os.environ, NETLIST=str(netlist), PARASITICS=str(spef),
                   CONSTRAINTS=str(layout.with_name("resolved.sdc")),
                   CELLS=str(at_corner(libs, corner)), MEMORY=str(at_corner(memory, corner)))
        log = out / f"margin-{corner}.rpt"
        with log.open("w") as stream:
            subprocess.run(["sta", "-no_init", "-exit", str(Path(__file__).with_suffix(".tcl"))],
                           env=env, stdout=stream, stderr=subprocess.STDOUT, check=True)
        return endpoints(log.read_text())

    with ThreadPoolExecutor(max_workers=3) as pool:
        repairs = list(candidates(list(pool.map(measure, corners))))
    with (out / "targets.csv").open("w", newline="") as fp:
        writer = csv.writer(fp, lineterminator="\n")
        writer.writerow(("pin", "min_hold_ns", "min_setup_ns"))
        writer.writerows(repairs)
    (out / "targets.txt").write_text("".join(pin + "\n" for pin, _, _ in repairs))
