# SPDX-License-Identifier: Apache-2.0
"""Cross-check SRAM A_CLK energy with the operations sampled at real clock edges.

Run from the project root after POWER_KEEP_VCD=1 make power. The ordinary
power reports and the PDK stay intact. A second OpenSTA pass with just the
A_CLK internal energy zeroed isolates this component for replacement.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import csv
import json
import math
import os
import re
import subprocess

if __package__:
    from .check_clocks import at_corner
    from .power_report import read_report
else:
    from check_clocks import at_corner
    from power_report import read_report


def zero_clock(library, target):
    """Return IHP scalar A_CLK energy in pJ indexed by (MEN, WEN, REN)."""
    text = library.read_text()
    if '1e-12 * J/toggle' not in text:
        raise ValueError("Expected IHP SRAM internal energy in pJ")
    begin = text.index("pin(A_CLK)")
    end = text.index("pin(A_DIN", begin)
    block = text[begin:end]
    table = {}
    pattern = (r'when\s*:\s*"([^"]+)";\s*rise_power\("scalar"\)\s*\{\s*'
               r'values\s*\(([\d.]+)\);\s*\}\s*fall_power\("scalar"\)\s*\{\s*'
               r'values\s*\(0\);')

    def replace(match):
        pins = match[1].replace(" ", "").split("&")
        if [p.lstrip("!") for p in pins] != ["A_MEN", "A_WEN", "A_REN"]:
            raise ValueError(f"Unexpected SRAM condition {pins}")
        key = tuple(int(not p.startswith("!")) for p in pins)
        table[key] = float(match[2])
        return match[0][:match.start(2)-match.start()] + "0" + match[0][match.end(2)-match.start():]

    muted = re.sub(pattern, replace, block)
    if len(table) != 8 or block.count("internal_power()") != 8:
        raise ValueError(f"Unexpected SRAM clock model in {library}")
    if library.resolve() == target.resolve():
        raise ValueError("Refusing to overwrite PDK")
    target.write_text(text[:begin] + muted + text[end:])
    return table


def operations(vcd, instances):
    """Use settled values immediately before the rising edge, ignoring delta order."""
    fields = {"A_MEN", "A_WEN", "A_REN", "A_CLK", "A_ADDR", "A_BM", "A_DIN"}
    pins = {n: {} for n in instances}
    stack, state, changes = [], {}, {}
    events = defaultdict(dict)
    edges = Counter()
    root = None
    ticks = []
    with vcd.open("rb") as f:
        for line in f:
            if line.startswith(b"$timescale"):
                if f.readline().strip() != b"1ps":
                    raise ValueError("Expected Icarus VCD in ps")
            elif line.startswith(b"$scope"):
                stack.append(line.split()[2].decode())
            elif line.startswith(b"$upscope"):
                stack.pop()
            elif line.startswith(b"$var"):
                ident, name = line.split()[3:5]
                if len(stack) == 2 and name == b"clk":
                    root = ident
                if len(stack) == 3 and stack[-1] in pins and name.decode() in fields:
                    pins[stack[-1]][name.decode()] = ident
            elif line.startswith(b"$enddefinitions"):
                break
        if root is None or any(set(row) != fields for row in pins.values()):
            raise ValueError(f"Incomplete SRAM pin dump in {vcd}")
        ids = {root} | {ident for row in pins.values() for ident in row.values()}
        time = None
        for line in f:
            if line[0] == 35 or line.startswith(b"$dumpoff"):
                if changes.get(root) == b"1" and state.get(root) == b"0":
                    ticks.append(time)
                for name, p in pins.items():
                    clk = p["A_CLK"]
                    if changes.get(clk) != b"1" or state.get(clk) != b"0":
                        continue
                    code = tuple(int(state[p[k]]) for k in ("A_MEN", "A_WEN", "A_REN"))
                    edges[code] += 1
                    if code == (0, 0, 0):
                        continue
                    if code not in ((1, 0, 1), (1, 1, 0)) or ticks[-1] != time:
                        raise ValueError(f"Unexpected SRAM operation on {name} at {time}")
                    addr = int(state[p["A_ADDR"]], 2)
                    mask = data = 0
                    if code[1]:
                        mask = int(state[p["A_BM"]], 2)
                        bits = state[p["A_DIN"]]
                        if int(bits.replace(b"x", b"0"), 2) & mask != int(bits.replace(b"x", b"1"), 2) & mask:
                            raise ValueError(f"Unknown write data on {name}")
                        data = int(bits.replace(b"x", b"0"), 2) & mask
                    events[len(ticks), name.split(".")[0]][name] = [addr, code[1], mask, data]
                state.update(changes)
                changes.clear()
                if line.startswith(b"$dumpoff"):
                    break
                time = int(line[1:])
            elif line[0] in b"01xz":
                if line[1:-1] in ids:
                    changes[line[1:-1]] = line[:1]
            elif line[0] == 98:
                value, ident = line[1:].split()
                if ident in ids:
                    changes[ident] = value
    if len(ticks) < 2 or any(b-a != 16666 for a, b in zip(ticks, ticks[1:])):
        raise ValueError("Expected a continuous 16.666 ns measurement clock")
    # Reassemble simultaneous writes without assuming aligned packet addresses.
    logical = []
    for (cycle, lane), row in events.items():
        (addr, write), = {(a, w) for a, w, m, v in row.values()}
        shift = {n: 32 if n.endswith("_hi") else 0 for n in row}
        mask = sum(v[2] << shift[n] for n, v in row.items())
        data = sum(v[3] << shift[n] for n, v in row.items())
        logical.append([cycle, lane, addr, write, mask, data])
    return len(ticks), edges, sorted(logical)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=Path("runs/wokwi"))
    parser.add_argument("--reports", type=Path, default=Path("test/output/power"))
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    run, reports = args.run, args.reports
    cfg = json.loads((run / "resolved.json").read_text())
    macro, = cfg["MACROS"].values()
    nl, = run.glob("final/nl/*.nl.v")
    spef, = run.glob("final/spef/nom/*.spef")
    sta, = run.glob("*-openroad-stapostpnr")
    out = reports / "sram-audit"
    out.mkdir(exist_ok=True)
    tcl = out / "without-clock-energy.tcl"
    tcl.write_text(Path("scripts/power.tcl").read_text().split("report_power -digits")[0] +
                   "report_power -digits 6\nexit\n")
    tables = {}
    for c in cfg["STA_CORNERS"]:
        tables[c] = zero_clock(Path(at_corner(macro["lib"], c)), out / (c+".lib"))
    with (reports / "power.csv").open() as f:
        rows = list(csv.DictReader(f))
    activity = {}

    def sample(workload):
        vcd, = reports.rglob(workload+".vcd")
        cycles, counts, ops = operations(vcd, macro["instances"])
        (out / (workload+".json")).write_text(json.dumps(ops)+"\n")
        return workload, (vcd, cycles, counts)

    def audit(row):
        task, corner = row["workload"], "nom_"+row["corner"]
        vcd, cycles, counts = activity[task]
        env = dict(os.environ, NETLIST=str(nl), PARASITICS=str(spef), ACTIVITY=str(vcd),
                   CONSTRAINTS=str(sta / corner / "resolved.sdc"),
                   CELLS=at_corner(cfg["CELL_LIBS"], corner), MEMORY=str(out / (corner+".lib")))
        log = out / f"{task}-{corner}.rpt"
        with log.open("w") as f:
            subprocess.run(["bash", "scripts/eda.sh", "sta", "-no_init", "-exit", str(tcl)],
                           stdout=f, stderr=subprocess.STDOUT, env=env, check=True)
        pins, values = read_report(log)
        if pins != int(row["annotated_pins"]):
            raise ValueError(f"Activity mismatch for {log}")
        measured = sum(tables[corner][code]*n for code, n in counts.items()) / (cycles * 16.666)
        modeled = float(row["macro_mW"]) - values[3]
        raw = float(row["total_mW"])
        # OpenSTA accumulates the chip and individual groups separately.
        # Compare the unaffected groups, switching and leakage directly.
        # Subtracting two rounded chip totals loses precision on high activity.
        raw_pins, full = read_report(reports / f"{task}-{row['corner']}.rpt")
        if (raw_pins != pins or not math.isclose(raw, full[-1], abs_tol=1e-7)
                or not math.isclose(float(row["macro_mW"]), full[3], abs_tol=1e-7)):
            raise ValueError(f"Original report mismatch for {log}")
        if modeled < -1e-6 or any(full[i] != values[i] for i in (0, 1, 2, 4, 6, 7)):
            raise ValueError(f"Non-clock power changed in {log}")
        return dict(workload=task, corner=row["corner"], cycles=cycles, pulses=sum(counts.values()),
                    reads=counts[1, 0, 1], writes=counts[1, 1, 0], modeled_mW=modeled,
                    sampled_mW=measured, macro_mW=values[3]+measured, total_mW=raw-modeled+measured)

    with ThreadPoolExecutor(args.jobs) as pool:
        activity = dict(pool.map(sample, dict.fromkeys(r["workload"] for r in rows)))
        result = list(pool.map(audit, rows))
    with (out / "energy.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(result[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(result)
    print(f"Cross-checked SRAM operations and clock energy for {len(result)} cases")


if __name__ == "__main__":
    main()
