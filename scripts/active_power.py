# SPDX-License-Identifier: Apache-2.0
"""Compare a paired power audit to the measured Revision 5 and 6 layouts."""
import argparse
import csv
import math
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "docs" / "revision6-power.csv"
CASES = ROOT / "test" / "power_cases.txt"
CORNERS = ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C")
ACTIVE = ("uart", "spi", "pulses", "delay", "guard", "single", "capture", "combined",
          "ps2", "spi0", "usb_data", "ether_frame", "usb_rx", "ether_rx")
WAITS = ("waiting", "pin")
RECEIVERS = ("rx_quiet", "rx_noise", "rx_extra")


def read(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    keyed = {(r["workload"], r["corner"]): r for r in rows}
    if len(keyed) != len(rows):
        raise ValueError(f"Duplicate workload and corner in {path}")
    return keyed


def compare(reference, audit):
    """Require matching windows and baseline, then test active and idle separately."""
    lengths = {row[0]: int(row[3]) for row in map(str.split, CASES.read_text().splitlines())}
    keys = [(k, c) for k in lengths for c in CORNERS]
    if set(lengths) != set(ACTIVE + WAITS + RECEIVERS + ("stopped",)):
        raise ValueError("Update the power workload groups")
    if audit.keys() != reference.keys() or audit.keys() != set(keys):
        raise ValueError("Missing or unexpected workload or corner")
    results = []
    for key in keys:
        workload, corner = key
        old, new = reference[key], audit[key]
        if int(old["cycles"]) != lengths[workload] or int(new["cycles"]) != lengths[workload]:
            raise ValueError(f"{key} changed activity window")
        for field in ("pulses", "reads", "writes"):
            if not (old["rev6_" + field] == new[field + "_before"] == new[field + "_after"]):
                raise ValueError(f"{key} changed memory activity")
        row = dict(workload=workload, corner=corner, cycles=lengths[workload])
        for name, source in (("total", "estimate"), ("dynamic", "dynamic"),
                             ("stock", "stock"), ("clock_tree", "clock_tree")):
            v5 = float(old[f"merged5_{name}_uW"])
            v6 = float(old[f"rev6_{name}_uW"])
            before, after = (1000 * float(new[f"{source}_{k}_mW"]) for k in ("before", "after"))
            if not all(math.isfinite(v) and v > 0 for v in (v5, v6, before, after)):
                raise ValueError(f"{key} invalid power")
            if not math.isclose(before, v5, abs_tol=0.001):
                raise ValueError(f"{key} control differs from merged Revision 5")
            row.update({f"original5_{name}_uW": old[f"rev5_{name}_uW"],
                        f"merged5_{name}_uW": f"{v5:.6f}", f"initial6_{name}_uW": f"{v6:.6f}",
                        f"revised6_{name}_uW": f"{after:.6f}",
                        f"{name}_vs_merged5_pct": f"{100 * (after / v5 - 1):.5f}",
                        f"{name}_vs_initial6_pct": f"{100 * (after / v6 - 1):.5f}"})
        results.append(row)
    return results


def check(rows):
    failures = []
    for corner in (*CORNERS, "all"):
        for label, workloads in (("active", ACTIVE), ("wait", WAITS), ("UART RX", RECEIVERS),
                                 ("stopped", ("stopped",)), ("historical", ACTIVE + WAITS + ("stopped",)),
                                 ("all", ACTIVE + WAITS + RECEIVERS + ("stopped",))):
            sample = [r for r in rows if r["workload"] in workloads
                      and (corner == "all" or r["corner"] == corner)]
            merged, initial, revised = [mean(float(r[tag + "_total_uW"]) for r in sample)
                                        for tag in ("merged5", "initial6", "revised6")]
            print(f"{corner:18} {label:10} {merged:.3f} / {initial:.3f} / {revised:.3f} uW"
                  f"  {100 * (revised / merged - 1):+.2f}% vs merged R5")
            if label == "active" and revised >= merged:
                failures.append(f"{corner} mean active power above or equal to merged R5")
    for r in rows:
        if r["workload"] not in ACTIVE and float(r["revised6_total_uW"]) > float(r["initial6_total_uW"]):
            failures.append(f"{r['workload']} {r['corner']} lost idle savings")
    if failures:
        raise ValueError("\n".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="paired audit directory with merged Revision 5 control")
    d = parser.parse_args().folder
    rows = compare(read(BASELINE), read(d / "comparison.csv"))
    with (d / "active-power.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print("Equal-weight means for merged R5 / initial R6 / revised R6")
    check(rows)


if __name__ == "__main__":
    main()
