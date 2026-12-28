#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reconcile routed IHP clock buffers by gate from a LibreLane final DEF.

Run python scripts/clock_inventory.py [path/to/run] to write a CSV to stdout.
Each gate owns only its output tree. Its input belongs to its parent's tree.
"""
from collections import Counter, defaultdict
import argparse
import csv
from pathlib import Path
import re
import sys

COLUMNS = ("buffers", "internal", "leaf", "balancing", "dummy_buffer",
           "dummy_inverter", "launch_inverter", "registers", "gates", "sram", "x1", "x2", "x4", "x8")


def inventory(run):
    """Read the clock graph and cross-check load counts with final metrics."""
    layout, = run.glob("final/def/*.def")
    text = layout.read_text().replace("\\", "")
    comp = text.split("\nCOMPONENTS ")[1].split("\nEND COMPONENTS")[0]
    cells = dict(re.findall(r"^    - (\S+) (\S+)", comp, re.M))
    nets = text.split("\nNETS ")[1].split("\nEND NETS")[0]
    parent = {}
    children = defaultdict(list)
    for net in nets.split("\n    - ")[1:]:
        # OpenROAD may mark the short inverter-to-CLK connection as SIGNAL.
        if "+ USE CLOCK" not in net and " CLK )" not in net:
            continue
        pins = re.findall(r"\( (\S+) (\S+) \)", net.split("+ USE")[0])
        driver, = [n for n, pin in pins if n == "PIN" or pin in ("X", "Y", "GCLK")]
        for inst, pin in pins:
            if inst == driver or cells[inst].startswith("sg13cmos5l_antenna"):
                continue
            if pin not in ("A", "CLK", "A_CLK") or inst in parent:
                raise ValueError(f"Unexpected clock connection at {inst}/{pin}")
            parent[inst] = driver
            children[driver].append(inst)

    gates = {n for n, cell in cells.items() if cell == "sg13cmos5l_lgcp_1"}
    buffers = {n for n in parent if cells[n].startswith("sg13cmos5l_buf_")}
    inverters = {n for n in parent if cells[n].startswith("sg13cmos5l_inv_") and children[n]}
    drivers = buffers | inverters
    if not gates or not gates <= parent.keys():
        raise ValueError("Expected connected integrated clock gates")
    rows = defaultdict(Counter)
    for inst, source in parent.items():
        seen = set()
        while source in drivers:
            if source in seen:
                raise ValueError(f"Clock loop at {source}")
            seen.add(source)
            source = parent[source]
        if source != "PIN" and source not in gates:
            raise ValueError(f"Unknown clock source {source}")
        row = rows["always_on" if source == "PIN" else source]
        cell = cells[inst]
        if inst in buffers:
            row["buffers"] += 1
            row["x" + cell.split("_")[-1]] += 1
            if inst.startswith("delaybuf_"):
                row["balancing"] += 1
            elif not children[inst] and inst.startswith("clkload"):
                row["dummy_buffer"] += 1
            elif any(n in buffers and children[n] for n in children[inst]):
                row["internal"] += 1
            elif children[inst]:
                row["leaf"] += 1
            else:
                raise ValueError(f"Unexpected unloaded buffer {inst}")
        elif inst in inverters:
            row["launch_inverter"] += 1
        elif cell.startswith("sg13cmos5l_inv_") and inst.startswith("clkload") and not children[inst]:
            row["dummy_inverter"] += 1
        elif inst in gates:
            row["gates"] += 1
        elif cell.startswith("sg13cmos5l_dfrbpq_"):
            row["registers"] += 1
        elif cell.startswith("RM_IHPSG13_"):
            row["sram"] += 1
        else:
            raise ValueError(f"Unclassified clock load {inst} ({cell})")

    with (run / "final/metrics.csv").open() as f:
        metrics = dict(csv.reader(f))
    totals = sum(rows.values(), Counter())
    classes = {
        "buffers": "clock_buffer",
        "gates": "clock_gate_cell",
        "registers": "sequential_cell",
        "sram": "macro",
    }
    if totals["dummy_inverter"] + totals["launch_inverter"] != int(
            metrics["design__instance__count__class:clock_inverter"]):
        raise ValueError("Clock inverter count disagrees with OpenROAD")
    for column, group in classes.items():
        if totals[column] != int(metrics["design__instance__count__class:" + group]):
            raise ValueError(f"{column} count disagrees with OpenROAD")
    if set(totals) - set(COLUMNS):
        raise ValueError(f"Unreported drive strengths {set(totals) - set(COLUMNS)}")
    rows["total"] = totals
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, nargs="?", default=Path("runs/wokwi"))
    data = inventory(parser.parse_args().run)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["source", *COLUMNS])
    for branch in sorted(data):
        writer.writerow([branch, *(data[branch][k] for k in COLUMNS)])
