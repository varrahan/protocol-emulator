# SPDX-License-Identifier: Apache-2.0
"""Choose private hold repairs on the extracted, clock-protected layout."""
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

# Both mode[1] and framed feed the lane 1 SNI mux and output-enable
# logic. Grow these five four-site repeaters into adjacent free sites.
# Values are the input net and the horizontal move, in DEF units.
PAD_DRIVERS = {
    "fanout1195": ("_11744_", 0),
    "fanout1193": ("net1195", -PITCH),
    "fanout1192": ("net1193", -PITCH),
    "fanout1191": ("net1192", -PITCH),
    "fanout1419": ("_11545_", 0),
}


def size_pad_drivers(netlist):
    """Apply the expected substitutions to the audit copy, preserving both pins."""
    for name, (source, _) in PAD_DRIVERS.items():
        dest = "net" + name.removeprefix("fanout")
        expected = {"A": source, "X": dest}
        if netlist.get(name) != ("buf_1", expected):
            raise ValueError(f"Unexpected output driver or signal at {name}")
        netlist[name] = "buf_2", expected


def hold_slacks(netlist, report):
    """Require complete data and enable coverage. Place worst data paths first."""
    # Both SNI enable outputs can be sized up to x2 during placement.
    flops = {n for n, (cell, _) in netlist.items() if cell.startswith("dfrbpq_")}
    gates = {n for n, (cell, _) in netlist.items() if cell == "lgcp_1"}
    data = [(n, v) for n, v in re.findall(r"^DATA (\S+)/D (\S+)", report, re.M) if n in flops]
    enables = []
    for path in report.partition("FIFO_PREVIEW ")[0].split("Startpoint: ")[1:]:
        gate = path.split("Endpoint: ")[1].split()[0]
        if "clock gating-check" not in path or "Path Type: min" not in path:
            raise ValueError("Expected gating hold path")
        slack, = re.findall(r"([-\d.]+) +slack \(", path)
        enables.append((gate, slack))
    if "Warning:" in report or "Error:" in report:
        raise ValueError("Check fast screening diagnostics")

    result = {}
    for names, readings, pin in [(flops, data, "D"), (gates, enables, "GATE")]:
        if not names or Counter(n for n, _ in readings) != Counter(names):
            raise ValueError(f"Incomplete {pin} hold coverage")
        for value, name in sorted((float(v), n) for n, v in readings):
            if not math.isfinite(value):
                raise ValueError(f"Unconstrained {name}/{pin}")
            result[name, pin] = value
    return result


def select_sinks(netlist, report):
    return [pin for pin, slack in hold_slacks(netlist, report).items() if slack < TARGET_NS]


# Per-corner data and enable reserves and estimated delay per local x1
# stage, in ns. The post-route checks use measured slack, never this model.
RESERVE = {
    "fast": (TARGET_NS + .017, .235, .036),
    "typ": (.447, .530, .058),
    "slow": (.790, 1.120, .090),
}


def fifo_readings(report):
    """Pair the peer RX launch slacks at all 72 destinations per direction."""
    views = {}
    for block in report.split("FIFO_PREVIEW ")[1:]:
        title, body = block.split("\n", 1)
        rows = re.findall(r"^Endpoint: (\S+).*?([-\d.]+)\s+slack \(", body, re.M | re.S)
        if title in views or len(rows) != 72 or len(dict(rows)) != 72:
            raise ValueError(f"Bad FIFO preview coverage for {title}")
        views[title] = {name: float(v) for name, v in rows}
    result = {}
    for direction in ("RX0-TX1", "RX1-TX0"):
        low, high = (views.get(direction + " " + k, {}) for k in ("min", "max"))
        if not low or low.keys() != high.keys():
            raise ValueError(f"Missing FIFO preview for {direction}")
        result[direction] = low, high
    return result


def fifo_reserve(report):
    """Top up short peer paths after extraction. Leave setup headroom per sink."""
    views = fifo_readings(report)
    counts = {}
    for direction, target, floor in (("RX0-TX1", .425, 14.38), ("RX1-TX0", .615, 14.68)):
        low, high = views[direction]
        for reg, slack in low.items():
            need = math.ceil((target - slack) / RESERVE["fast"][2])
            room = math.floor((high[reg] - floor) / .080)
            if min(need, room) > 0:
                counts[reg, "D"] = min(need, room)
    return counts


def margin_targets(netlist, reports):
    """Account for slow external launches and local fast feedback together."""
    if reports.keys() != RESERVE.keys():
        raise ValueError("Missing extracted hold corner")
    counts = {}
    for corner, (data, gate, delay) in RESERVE.items():
        for sink, slack in hold_slacks(netlist, reports[corner]).items():
            deficit = (gate if sink[1] == "GATE" else data) - slack
            if deficit > 0:
                counts[sink] = max(counts.get(sink, 0), math.ceil(deficit / delay))
    if "lane0.txq.store_gate" in netlist:
        for sink, count in fifo_reserve(reports["fast"]).items():
            counts[sink] = max(counts.get(sink, 0), count)
    targets = private_targets(netlist, counts)
    return [pin for pin, count in zip(targets, counts.values(), strict=True) for _ in range(count)]


def private_targets(netlist, sinks):
    """Split only the selected input. Preserve all other loads and prior guards."""
    guards = {p["X"]: n for n, (_, p) in netlist.items() if n.startswith("hold_guard_")}
    connections = defaultdict(list)
    for inst, (master, pins) in netlist.items():
        for pin, net in pins.items():
            connections[net].append((inst, master, pin))
    result = []
    for name, port in sinks:
        seen = set()
        while True:
            signal = netlist[name][1][port]
            terms = connections[signal]
            if len(terms) > 2 and signal not in guards:
                # The packet banks share reset/load expressions across bits.
                # A private guard may share its input with the neighboring
                # AND-OR decode. Its output must still be point-to-point.
                drivers = [i for i, _, p in terms if p in {"Q", "X", "Y"}]
                if len(drivers) == 1 and all(
                        i == drivers[0] or (m.startswith("dfrbpq_") and p == "D") or
                        (i.startswith("hold_guard_") and p == "A") or
                        (name.startswith("hold_guard_") and p == "B1" and
                         m.startswith(("a21o_", "a22oi_"))) for i, m, p in terms):
                    break
            if len(terms) != 2 or signal in seen:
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


def check_pad_tracks(layout):
    """Screen both x2 pin access tracks against the protected clock routes."""
    clocks, _ = tracks(layout)
    seen = set()
    for name, x, y, orient in re.findall(
            r"^    - (\S+) sg13cmos5l_buf_2 [^;\n]*\+ (?:PLACED|FIXED) "
            r"\( (\d+) (\d+) \) (N|FS|FN|S) ;", layout, re.M):
        if name not in PAD_DRIVERS:
            continue
        # A and X are four and two sites from the left of this five-site
        # master. A left/right mirror changes those offsets to one and three.
        offsets = (1, 3) if orient in ("FN", "S") else (4, 2)
        for pin, offset in zip(("A", "X"), offsets):
            track = int(x) + offset * PITCH
            if track in clocks[int(y)]:
                raise ValueError(f"{name}/{pin} conflicts with clock track at x={track}")
        seen.add(name)
    if missing := PAD_DRIVERS.keys() - seen:
        raise ValueError(f"Missing placed x2 drivers: {sorted(missing)}")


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


def margin_reports(directory):
    return {corner: (directory / f"{corner}.rpt").read_text() for corner in RESERVE}


def write_margin(directory, nl, layout, lef):
    directory = Path(directory)
    netlist = cells(nl.read_text())
    targets = margin_targets(netlist, margin_reports(directory))
    with (directory / "captures.txt").open("w") as f:
        for row in placement(layout.read_text(), lef.read_text(), targets):
            print(*row, file=f)
    size_pad_drivers(netlist)
    with (directory / "drivers.txt").open("w") as drivers, (directory / "offsets.txt").open("w") as offsets:
        for name, (_, dx) in PAD_DRIVERS.items():
            print(name, "buf_1", "buf_2", file=drivers)
            print(name, dx, file=offsets)
    write_clock_patches({n: v for n, v in clock_nets(layout).items() if "+ FIXED " not in v}, directory)


def screen(directory, nl, layout, lef, spef, views, fifo_pins):
    for corner, (cells_lib, sram_lib) in views.items():
        env = dict(os.environ, NETLIST=str(nl), PARASITICS=str(spef), CELLS=str(cells_lib),
                   MEMORY=str(sram_lib), CONSTRAINTS=str(layout.with_name("resolved.sdc")))
        env["FIFO_PATHS"] = fifo_pins if corner == "fast" else ""
        with (directory / f"{corner}.rpt").open("w") as log:
            subprocess.run(["sta", "-no_init", "-exit", str(Path(__file__).with_suffix(".tcl"))],
                           stdout=log, stderr=subprocess.STDOUT, env=env, check=True)
    write_margin(directory, nl, layout, lef)


def verify_margin(original, final, reports):
    before = cells(original)
    targets = margin_targets(before, reports)
    size_pad_drivers(before)
    verify_buffers(before, cells(final), targets, "marginbuf_eco_")
    print(f"Verified {len(PAD_DRIVERS)} lane 1 output driver sizes and connections")
    print(f"Verified {len(targets)} hold buffers on {len(set(targets))} inputs at three corners")
