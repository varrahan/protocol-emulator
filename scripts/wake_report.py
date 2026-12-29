# SPDX-License-Identifier: Apache-2.0
"""Count clock edges in normalized gate-level VCDs from a paired power replay."""
import argparse
import csv
from pathlib import Path
import re

if __package__:
    from .power_report import CASES
else:
    from power_report import CASES


def clock_edges(path, cycles):
    """VCDs start and end at a settled falling edge. Reject X or incomplete pulses."""
    with path.open("rb") as f:
        pins = {}
        for line in f:
            if line == b"$enddefinitions $end\n":
                break
            m = re.fullmatch(rb"\$var wire 1 (\S+) (clk|core_clk|interface_clk) \$end\n", line)
            if m:
                name = m[2].decode()
                if name in pins:
                    raise ValueError(f"{path}: duplicate {name}")
                pins[name] = m[1]
        if pins.keys() != {"clk", "core_clk", "interface_clk"}:
            raise ValueError(f"{path}: missing clock")
        body = f.read()
    results = {}
    for name, symbol in pins.items():
        def changes(value):
            return body.count(b"\n" + value + symbol + b"\n")

        rises = changes(b"1")
        if changes(b"0") != rises + 1 or changes(b"x") or changes(b"z"):
            raise ValueError(f"{path}: incomplete or unknown {name}")
        results[name] = rises
    if results["clk"] != cycles or not 0 <= results["interface_clk"] <= results["core_clk"] <= cycles:
        raise ValueError(f"{path}: invalid clock counts {results}")
    return results["core_clk"], results["interface_clk"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="replay_power.py output folder")
    args = parser.parse_args()
    rows = []
    for line in CASES.read_text().splitlines():
        name, _, _, length = line.split()
        counts = [clock_edges(args.folder / view / f"{name}.vcd", int(length))
                  for view in ("control", "power")]
        rows.append((name, length, *counts[0], *counts[1]))
    with (args.folder / "clocks.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("workload", "cycles", "core_before", "interface_before",
                         "core_after", "interface_after"))
        writer.writerows(rows)


if __name__ == "__main__":
    main()
