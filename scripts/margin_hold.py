# SPDX-License-Identifier: Apache-2.0
"""Choose private fast hold repairs on the extracted, clock-protected layout."""
from collections import Counter, defaultdict
from pathlib import Path
import math
import os
import re
import subprocess

if __package__:
    from .fast_hold import clock_nets
    from .hold_recovery import cells, verify_buffers, write_clock_patches
else:
    from fast_hold import clock_nets
    from hold_recovery import cells, verify_buffers, write_clock_patches


TARGET_NS = 0.200
PITCH, HEIGHT = 480, 3780  # IHP CoreSite in 1 nm DEF units
WIDTH = 4 * PITCH  # sg13cmos5l_buf_1


def select_sinks(netlist, report):
    """Require complete data and enable coverage. Place worst data paths first."""
    flops = {n for n, (cell, _) in netlist.items() if cell == "dfrbpq_1"}
    gates = {n for n, (cell, _) in netlist.items() if cell == "lgcp_1"}
    data = [(n, v) for n, v in re.findall(r"^DATA (\S+)/D (\S+)", report, re.M) if n in flops]
    enables = []
    for path in report.split("Startpoint: ")[1:]:
        gate = path.split("Endpoint: ")[1].split()[0]
        if "clock gating-check" not in path or "Path Type: min" not in path:
            raise ValueError("Expected gating hold path")
        slack, = re.findall(r"([-\d.]+) +slack \(", path)
        enables.append((gate, slack))
    if "Warning:" in report or "Error:" in report:
        raise ValueError("Check fast screening diagnostics")

    result = []
    for names, readings, pin in [(flops, data, "D"), (gates, enables, "GATE")]:
        if not names or Counter(n for n, _ in readings) != Counter(names):
            raise ValueError(f"Incomplete {pin} hold coverage")
        for value, name in sorted((float(v), n) for n, v in readings):
            if not math.isfinite(value):
                raise ValueError(f"Unconstrained {name}/{pin}")
            if value < TARGET_NS:
                result.append((name, pin))
    return result


def private_targets(netlist, sinks):
    """Preserve any existing chain of guards immediately before the capture."""
    guards = {p["X"]: n for n, (_, p) in netlist.items() if n.startswith("hold_guard_")}
    counts = Counter(v for _, pins in netlist.values() for v in pins.values())
    result = []
    for name, port in sinks:
        seen = set()
        while True:
            signal = netlist[name][1][port]
            if counts[signal] != 2 or signal in seen:
                raise ValueError(f"Expected private branch at {name}/{port}")
            seen.add(signal)
            if signal not in guards:
                break
            name, port = guards[signal], "A"
        result.append((name, port))
    if len(set(result)) != len(result):
        raise ValueError("Duplicate margin repair")
    return result


def tracks(layout):
    """Project low-metal tracks onto rows. Keep buffer pins off fixed clocks."""
    clocks, signals = defaultdict(set), defaultdict(set)
    for net in layout.split("\nNETS ")[1].split("\nEND NETS")[0].split(";"):
        occupied = clocks if "+ USE CLOCK" in net else signals
        for layer, x, y, x1, y1 in re.findall(
                r"Metal([12]) \( (\d+) (\d+)(?: \d+)? \)(?: \( ([*\d]+) ([*\d]+)(?: \d+)? \))?", net):
            x, y = int(x), int(y)
            left, right = sorted((x, int(x1) if x1.isdigit() else x))
            low, high = sorted((y, int(y1) if y1.isdigit() else y))
            for row in range(low // HEIGHT, high // HEIGHT + 1):
                bottom = row * HEIGHT
                # Metal2 near the supply rails clears the signal access points.
                if layer == "1" or (low <= bottom + HEIGHT - 420 and high >= bottom + 420):
                    for col in range(left // PITCH, right // PITCH + 1):
                        occupied[bottom].add(col * PITCH)
    return clocks, signals


def placement(layout, lef, targets):
    """Greedily reserve local sites using distance and two pin-access tracks."""
    if "UNITS DISTANCE MICRONS 1000 ;" not in layout:
        raise ValueError("Expected IHP layout in nm")
    widths = {cell: round(1000 * float(width)) for cell, width in re.findall(
        r"^MACRO (\S+).*?\bSIZE ([0-9.]+) BY", lef, re.M | re.S)}
    if widths["sg13cmos5l_buf_1"] != WIDTH:
        raise ValueError("Unexpected buffer width")
    rows, sites, coords = {}, set(), {}
    for x, y, orient, count in re.findall(
            r"^ROW \S+ CoreSite (\d+) (\d+) (N|FS) DO (\d+) BY 1 STEP 480 0", layout, re.M):
        rows[int(y)] = orient
        sites.update((int(x) + i * PITCH, int(y)) for i in range(int(count)))
    for name, cell, x, y, orient in re.findall(
            r"^    - (\S+) (\S+) [^;\n]*\+ (?:PLACED|FIXED) \( (\d+) (\d+) \) (\w+) ;", layout, re.M):
        if cell not in widths:  # The floorplan removes SRAM rows.
            continue
        x, y = int(x), int(y)
        coords[name] = x + (widths[cell] - PITCH if orient in ("FN", "S") else PITCH), y
        for offset in range(0, widths[cell], PITCH):
            sites.discard((x + offset, y))
    clocks, signals = tracks(layout)
    for name, port in targets:
        cx, cy = coords[name]
        best = None
        for dy in range(-9, 10):
            y = cy + dy * HEIGHT
            for dx in range(-94, 95):
                x = cx + dx * PITCH
                pins = (x + PITCH, x + 3 * PITCH)
                if any(pin in clocks[y] for pin in pins):
                    continue
                if not all((x + i, y) in sites for i in range(0, WIDTH, PITCH)):
                    continue
                # Allow a 5.5 um detour per occupied pin track to limit rip-up.
                cost = abs(cx - pins[1]) + abs(cy - y) + 5500 * sum(p in signals[y] for p in pins)
                if best is None or (cost, x, y) < best:
                    best = cost, x, y
        if best is None:
            raise ValueError(f"No clear local site for {name}/{port}")
        _, x, y = best
        for i in range(0, WIDTH, PITCH):
            sites.remove((x + i, y))
        yield name, port, x, y, rows[y]


def write_margin(directory, nl, layout, lef):
    directory = Path(directory)
    netlist = cells(nl.read_text())
    sinks = select_sinks(netlist, (directory / "screen.rpt").read_text())
    targets = private_targets(netlist, sinks)
    with (directory / "captures.txt").open("w") as f:
        for row in placement(layout.read_text(), lef.read_text(), targets):
            print(*row, file=f)
    (directory / "drivers.txt").write_text("")
    write_clock_patches({n: v for n, v in clock_nets(layout).items() if "+ FIXED " not in v}, directory)


def screen(directory, nl, layout, lef, spef, cells_lib, sram_lib):
    env = dict(os.environ, NETLIST=str(nl), PARASITICS=str(spef), CELLS=str(cells_lib),
               MEMORY=str(sram_lib), CONSTRAINTS=str(layout.with_name("resolved.sdc")))
    with (directory / "screen.rpt").open("w") as log:
        subprocess.run(["sta", "-no_init", "-exit", str(Path(__file__).with_suffix(".tcl"))],
                       stdout=log, stderr=subprocess.STDOUT, env=env, check=True)
    write_margin(directory, nl, layout, lef)


def verify_margin(original, final, report):
    before = cells(original)
    targets = private_targets(before, select_sinks(before, report))
    verify_buffers(before, cells(final), targets, "marginbuf_eco_")
    print(f"Verified {len(targets)} private repairs from extracted fast hold slacks")
