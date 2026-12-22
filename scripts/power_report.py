# SPDX-License-Identifier: Apache-2.0
"""Convert OpenSTA report_power groups to mW with explicit workload/corner keys."""
import csv
import math
from pathlib import Path
import sys

GROUPS = ("Sequential", "Combinational", "Clock", "Macro", "Pad", "Total")


def read_report(path):
    groups = {}
    pins = None
    unannotated = None
    for line in path.read_text().splitlines():
        terms = line.split()
        if len(terms) == 2 and terms[0] == "vcd":
            pins = int(terms[1])
        if len(terms) == 2 and terms[0] == "unannotated":
            unannotated = int(terms[1])
        if len(terms) >= 5 and terms[0] in GROUPS:
            groups[terms[0]] = [1000 * float(v) for v in terms[1:5]]
    if not pins or unannotated != 0 or set(groups) != set(GROUPS):
        raise ValueError(f"Incomplete activity or power table in {path}")
    # The tool accumulates group and design totals separately. Allow a 0.1% difference.
    if not math.isclose(sum(v[3] for k, v in groups.items() if k != "Total"),
                        groups["Total"][3], rel_tol=1e-3):
        raise ValueError(f"Inconsistent group sum in {path}")
    return pins, [groups[k][3] for k in GROUPS[:-1]] + groups["Total"]


def summarize(directory, corners):
    with (directory / "power.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["workload", "corner", "annotated_pins"] +
                        [k.lower()+"_mW" for k in GROUPS[:-1]] +
                        ["internal_mW", "switching_mW", "leakage_mW", "total_mW"])
        for workload in ("stopped", "waiting", "uart", "spi", "pulses",
                         "delay", "guard", "single", "pin", "capture",
                         "combined", "ps2", "spi0", "usb_data", "ether_frame",
                         "usb_rx", "ether_rx"):
            for corner in corners:
                pins, values = read_report(directory / f"{workload}-{corner}.rpt")
                writer.writerow([workload, corner, pins] + [f"{v:.8f}" for v in values])


if __name__ == "__main__":
    summarize(Path(sys.argv[1]), sys.argv[2:])
