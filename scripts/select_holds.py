# SPDX-License-Identifier: Apache-2.0
"""Select setup drivers and local hold repairs from the first route."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import csv
import math
import os
import re
import subprocess

from scripts.check_clocks import at_corner, fifo_paths, fifo_pin_list
from scripts.hold_eco import GUARD_NS, PREVIEW_NS, fifo_padding
from scripts.clock_trim import launch_taps, plan, read_tree

CELL = "sg13cmos5l_dlygate4sd3_1"
TCL = Path(__file__).with_name("hold_paths.tcl")


def local_loads(layout):
    """Filter for small data rewires. Never touch the hand-placed half-TX repair."""
    text = layout.read_text()
    if "UNITS DISTANCE MICRONS 1000 ;" not in text:
        raise ValueError("Unsupported DEF scale")
    cells = {name: (master, int(x), int(y)) for name, master, x, y in re.findall(
        r"^    - (\S+) (\S+) .*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)", text, re.M)}
    nets = text.split("\nNETS ")[1].split("\nEND NETS")[0]
    connections = {}
    for header in re.findall(r"^    - \S+ (.*?)\+ USE SIGNAL", nets, re.M):
        if "( hold" not in header or "( PIN " in header:
            continue
        pins = re.findall(r"\( (\S+) (\S+) \)", header)
        for inst, pin in pins:
            if re.fullmatch(r"hold\d+", inst):
                connections[inst, pin] = [other for other, _ in pins if other != inst]

    result = {}
    for name, (master, x, y) in cells.items():
        if master != CELL or not 1 <= len(connections.get((name, "A"), [])) <= 6:
            continue
        loads = connections.get((name, "X"), [])
        if len(loads) != 1 or loads[0] not in cells:
            continue
        dest, u, v = cells[loads[0]]
        if dest.startswith(("RM_", "sg13cmos5l_lgcp", "sg13cmos5l_antenna")):
            continue
        if abs(x-u) + abs(y-v) <= 35000:
            result[name] = dest
    return result


def local_holds(layout):
    return set(local_loads(layout))


def clears_guard(score, master):
    # Masking an arc retains the old driver's load and input slew.
    # Direct register rewires lost up to 6.91 ps near the threshold
    # on the first packet-gated route. Reserve 10 ps for that change.
    reserve = 0.010 if master.startswith("sg13cmos5l_dfrbpq_") else 0.0
    return math.isfinite(score) and score >= GUARD_NS + reserve


# Apply the same drive changes as Project.TrimClocks in a disposable
# timing netlist. A zero-delay SDF arc approximates each stage bypass.
# The actual post-route guard uses the final SPEF without these overrides.
def preview_trim(netlist, out, setup=None, launch=None):
    text = netlist.read_text()
    tree = read_tree(text)
    bypass, small = plan(tree)
    remaining = set(small)

    def resize(match):
        name = match[1].lstrip("\\")
        if name not in remaining:
            return match[0]
        remaining.remove(name)
        return match[0].replace("buf_2", "buf_1", 1)

    preview = re.sub(r"\bsg13cmos5l_buf_2\s+(\S+)\s+\(", resize, text)
    if remaining:
        raise ValueError(f"Missing trim drivers {sorted(remaining)}")
    replacements = {n: (kind, 1, size) for n, (kind, size) in (setup or {}).items()}
    replacements.update({n: ("buf", size, size * 2) for n, size in (launch or {}).items()})

    def size_driver(match):
        change = replacements.pop(match[2], None)
        if change is None:
            return match[0]
        kind, old, new = change
        if match[1] != f"{kind}_{old}":
            raise ValueError(f"Unexpected setup driver {match[2]}")
        return match[0].replace(match[1], f"{kind}_{new}", 1)

    preview = re.sub(r"\bsg13cmos5l_(\w+)\s+(\S+)\s+\(", size_driver, preview)
    if replacements:
        raise ValueError(f"Missing setup drivers {sorted(replacements)}")
    # Include the same falling-edge clock connections in the hold screen.
    for inv, source in launch_taps(tree).items():
        driver, port = ("lgcp_1", "GCLK") if source.endswith(".packet_gate") else ("buf_2", "X")
        buf = re.search(r"^[ \t]+sg13cmos5l_" + driver + r" \\?" + re.escape(source) +
                        r"\s+\([^;]*\." + port + r"\(([^)]+)\)", text, re.M)
        if not buf:
            raise ValueError(f"Missing launch source {source}")
        pattern = r"(^[ \t]+sg13cmos5l_inv_\d+ \\?" + re.escape(inv) + r"\s+\([^;]*\.A\()[^)]+"
        preview, count = re.subn(pattern, lambda m: m[1] + buf[1], preview, flags=re.M)
        if count != 1:
            raise ValueError(f"Missing launch clock {inv}")
    out.write_text(preview)
    return bypass


def setup_drivers(report):
    """Size only heavily loaded data drivers on the worst SRAM read paths."""
    section = report.partition("SETUP_BEGIN\n")[2].partition("SETUP_END")
    paths = section[0].split("Startpoint: ")[1:]
    if not section[1] or not paths:
        raise ValueError("Missing SRAM setup paths")
    result = {}
    for path in paths:
        match = re.search(r"([-\d.]+)\s+slack \((?:MET|VIOLATED)\)", path)
        if not match or not re.match(r"lane[01]\.sram_(?:lo|hi)\s", path):
            raise ValueError("Incomplete SRAM setup report")
        slack = float(match[1])
        if slack >= 2.15:
            continue
        # OpenSTA reports pF. Reserve x4 for at least 65 fF. Protect
        # shorter branches on these paths down to 30 fF with x2.
        for cap, name, kind in re.findall(
                r"^ +([\d.]+) +[\d.]+ +[\d.]+ [v^] (\w+)/[XY] \(sg13cmos5l_(buf|inv)_1\)",
                path.split("data arrival time")[0], re.M):
            if float(cap) >= 0.065:
                result[name] = kind, 4
            elif float(cap) >= 0.030:
                result.setdefault(name, (kind, 2))
    return result


def output_drivers(report):
    """Protect loaded repeaters on the worst enable and data output paths."""
    path, end, _ = report.partition("OUTPUT_BEGIN\n")[2].partition("OUTPUT_END")
    if not end or not re.search(r"^Endpoint: uio_oe\[\d+\] ", path, re.M):
        raise ValueError("Missing output enable setup path")
    # OpenSTA reports pF. Restrict this to fanout repeaters, leaving
    # the clock tree, final port drivers and point-to-point wires alone.
    data, end, _ = report.partition("DATA_BEGIN\n")[2].partition("DATA_END")
    if not end or not re.search(r"^Endpoint: uio_out\[\d+\] ", data, re.M):
        raise ValueError("Missing output data setup path")
    loads = [(float(cap), name) for cap, name in re.findall(
        r"^ +([\d.]+) +[\d.]+ +[\d.]+ [v^] (fanout\d+)/X \(sg13cmos5l_buf_1\)",
        path + data, re.M)]
    return {name: ("buf", 2) for cap, name in loads if cap >= 0.052}


def mask(path, names, bypass=()):
    # Override just the selected A->X cell arcs in a disposable STA process.
    # The extracted net delays remain in the model. Signoff uses no overlay.
    with path.open("w") as f:
        f.write('(DELAYFILE\n(SDFVERSION "3.0")\n(DESIGN "tt_um_varrahan_protocol_emulator")\n'
                '(DIVIDER .)\n(TIMESCALE 1ns)\n')
        for name in sorted(names):
            f.write(f'(CELL (CELLTYPE "{CELL}") (INSTANCE {name}) '
                    '(DELAY (ABSOLUTE (IOPATH A X (0:0:0) (0:0:0)))))\n')
        for name in bypass:
            f.write(f'(CELL (CELLTYPE "sg13cmos5l_buf_2") (INSTANCE {name}) '
                    '(DELAY (ABSOLUTE (IOPATH A X (0:0:0) (0:0:0)))))\n')
        f.write(')\n')


def probe(report, names):
    scores = {}
    for block in report.split("PROBE ")[1:]:
        name = block.split("/", 1)[0]
        if name not in names:
            continue
        endpoint = re.search(r"Endpoint: (\S+)", block)[1]
        if endpoint.endswith((".sram", ".sram_lo", ".sram_hi")) or "clock gating-check" in block:
            continue
        delay = re.search(rf"^ +([-\d.]+) +[-\d.]+ [v^] {name}/X ", block, re.M)
        slack = re.search(r"([-\d.]+) +slack \((?:MET|VIOLATED)\)", block)
        scores[name] = float(slack[1]) - float(delay[1])
    return scores


def destinations(report):
    """All endpoints downstream of each candidate, independent of path rank."""
    return {cell: set(pins.split()) for cell, pins in re.findall(
        r"^SINKS (hold\d+)/X (.*)$", report, re.M)}


def one_per_destination(scores, sinks):
    """Prefer local changes with fewer affected pins, then the most margin."""
    used = set()
    chosen = set()
    for name in sorted(scores, key=lambda n: (len(sinks[n]), -scores[n], n)):
        if not math.isfinite(scores[name]) or scores[name] < GUARD_NS:
            continue
        if sinks[name] and used.isdisjoint(sinks[name]):
            chosen.add(name)
            used.update(sinks[name])
    return chosen


def launch_buffers(reports, layout):
    """Double slow fanout buffers only where the next size fits in place."""
    stages = {}
    for report in reports:
        for delay, name, drive in re.findall(
            r"^\s*([0-9.]+)\s+[0-9.]+ [v^] (fanout\d+)/X \(sg13cmos5l_buf_([12])\)",
            report, re.M
        ):
            if float(delay) >= 0.300:
                stages[name] = int(drive)
    rows = {}
    for name, x, y in re.findall(
        r"^    - (\S+) \S+ .*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)", layout, re.M
    ):
        rows.setdefault(y, []).append((int(x), name))
    # SG13 CMOS 5L x2 and x4 widths in DEF units (1,000 per micron).
    selected = {}
    for row in rows.values():
        row.sort()
        for (x, name), (right, _) in zip(row, row[1:]):
            if name in stages and right - x >= {1: 2400, 2: 3840}[stages[name]]:
                selected[name] = stages[name]
    return selected


def critical_drivers(report, setup):
    """Reserve setup on SNI and SRAM data paths using equivalent larger cells."""
    stages = {}
    # Only the selected data arcs, never clock tree devices.
    for delay, name, kind, strength in re.findall(
        r"^\s*([0-9.]+)\s+[0-9.]+ [v^] ((?:fanout|wire)\d+|_\d+_)/[XY] "
        r"\(sg13cmos5l_(buf|nor2b?|nor3|nor4|nand2b?|and[234]|or[234]|mux2|a21oi?)_([12])\)",
        report.split("RAM_MARGIN ", 1)[0], re.M
    ):
        delay = float(delay)
        if kind == "buf" and delay > .220:
            if strength == "2" and name not in setup:
                stages[name] = 2
            elif delay > .300 or strength == "2":
                setup[name] = ("buf", 4)
            else:
                setup.setdefault(name, ("buf", 2))
        elif kind != "buf" and strength == "1" and delay > .260:
            setup[name] = (kind, 2)
    return stages


def select(out, corners, libs, memory, nl, spef, layout):
    """Reject cumulative over-pruning, including multiple cells on one path."""
    loads = local_loads(layout)
    candidates = set(loads)
    if not candidates or len(corners) != 3:
        raise ValueError("Expected local repair candidates and all three IHP corners")

    sinks = {name: set() for name in candidates}
    preview = out / "trim-preview.v"
    slow, = [corner for corner in corners if "_slow_" in corner]
    typical, = [corner for corner in corners if "_typ_" in corner]
    tree = read_tree(nl.read_text())
    fifo = fifo_paths(tree)
    launch = [f"{name}/D" for name, (_, _, q) in tree.items()
              if q and q.endswith((".stream.sni_data", ".stream.sni_enable"))]

    def evaluate(stage, names):
        sdf = out / f"{stage}.sdf"
        trimmed = stage in ("trim", "sized", "guard")
        if stage != "single":
            mask(sdf, names, bypass if trimmed else ())

        def measure(corner):
            env = dict(os.environ, NETLIST=str(preview if trimmed else nl),
                       PARASITICS=str(spef),
                       CONSTRAINTS=str(layout.with_name("resolved.sdc")),
                       CELLS=str(at_corner(libs, corner)), MEMORY=str(at_corner(memory, corner)))
            if stage == "single":
                env["HOLD_DESTINATIONS"] = "1"
                if corner == slow:
                    env["SRAM_SETUP"] = "1"
                if corner == typical:
                    env["OUTPUT_SETUP"] = "1"
            else:
                env["HOLD_MASK"] = str(sdf)
            if stage == "trim" and launch:
                env["SNI_LAUNCH"] = " ".join(launch)
                env["SNI_HEADROOM"] = "1"
            if stage == "sized" and corner == slow:
                env["READ_HEADROOM"] = "1"
            if stage == "guard" and "_fast_" in corner:
                env["FIFO_PATHS"] = fifo_pin_list(fifo)
            path = out / f"{stage}-{corner}.rpt"
            with path.open("w") as log:
                subprocess.run(["sta", "-no_init", "-exit", str(TCL)], env=env, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
            report = path.read_text()
            if "Error:" in report or "Warning:" in report:
                raise ValueError(f"Unclean timing probe in {path}")
            if stage == "single":
                return probe(report, names), destinations(report)
            scores = {n: float(t) for n, t in re.findall(r"^ARC (hold\d+)/X ([-.0-9e+]+)$", report, re.M)}
            if not names <= scores.keys() or not all(math.isfinite(scores[n]) for n in names):
                raise ValueError(f"Missing pin slack in {path}")
            if trimmed:
                # An endpoint may have another, shorter path which does
                # not pass through the selected cell. Protect it as well.
                margins = {pin: float(value) for pin, value in re.findall(
                    r"^D_MARGIN (\S+) (\S+) ", report, re.M)}
                if not margins:
                    raise ValueError(f"No register margins in {path}")
                for n in names:
                    for pin in sinks[n]:
                        if pin.endswith("/D"):
                            if pin not in margins or not math.isfinite(margins[pin]):
                                raise ValueError(f"Missing clock projection for {pin}")
                            scores[n] = min(scores[n], margins[pin])
            return scores

        with ThreadPoolExecutor(max_workers=len(corners)) as executor:
            results = list(executor.map(measure, corners))
        if stage == "single":
            for scores, endpoints in results:
                for name in scores:
                    if not endpoints.get(name):
                        raise ValueError(f"Missing fanout endpoints for {name}")
                    sinks[name].update(endpoints[name])
            results = [scores for scores, _ in results]
        common = names.intersection(*(row.keys() for row in results))
        worst = {n: min(row[n] for row in results) for n in common}
        return worst, {n for n, score in worst.items() if clears_guard(score, loads[n])}

    single, eligible = evaluate("single", candidates)
    setup = setup_drivers((out / f"single-{slow}.rpt").read_text())
    for name, driver in output_drivers((out / f"single-{typical}.rpt").read_text()).items():
        setup.setdefault(name, driver)
    bypass = preview_trim(nl, preview, setup)
    # A short path to a macro or its clock gate can be hidden behind a
    # worse register path. Protect every such sink, regardless of path rank.
    eligible = {n for n in eligible if not any(
        ".sram_" in pin or pin.endswith("/GATE") for pin in sinks[n])}
    pool = one_per_destination({n: single[n] for n in eligible}, sinks)
    if not pool:
        raise ValueError("No independent hold candidates")
    joint, keep = evaluate("joint", pool)
    if not keep:
        raise ValueError("No hold candidates passed the combined screen")
    projected, _ = evaluate("trim", keep)
    if any(q == "waiting" for _, _, q in tree.values()):
        drivers = critical_drivers((out / f"trim-{slow}.rpt").read_text(), setup)
        preview_trim(nl, preview, setup, drivers)
        projected, _ = evaluate("sized", keep)
        drivers.update(critical_drivers((out / f"sized-{slow}.rpt").read_text(), setup))
        preview_trim(nl, preview, setup, drivers)
        projected, _ = evaluate("sized", keep)
    else:
        reports = ((out / f"trim-{corner}.rpt").read_text() for corner in corners)
        drivers = launch_buffers(reports, layout.read_text())
    with (out / "setup.txt").open("w") as f:
        for name, (kind, strength) in sorted(setup.items()):
            print(name, kind, strength, file=f)
    # A repeater already resized in the preview must not be sized twice.
    with (out / "launch.txt").open("w") as f:
        for name, drive in sorted(drivers.items()):
            if name not in setup:
                print(name, drive, file=f)
    keep = {n for n in keep if projected[n] >= PREVIEW_NS}
    if not keep:
        raise ValueError("No hold candidates passed the trimmed-clock screen")
    final, confirmed = evaluate("confirm", keep)
    if confirmed != keep:
        raise ValueError("Hold selection did not pass its combined-delay check")
    # The first trim screen also masks delays we decided to keep. Restore
    # those arcs before choosing new delay cells on the projected tree.
    guarded, _ = evaluate("guard", keep)
    fast, = out.glob("guard-*fast*.rpt")
    with (out / "fifo.txt").open("w") as f:
        slow_report = (out / f"guard-{slow}.rpt").read_text()
        for pin, cells in sorted(fifo_padding(fast.read_text(), slow_report).items()):
            print(pin, *cells, file=f)
    if any(guarded[n] < GUARD_NS for n in keep):
        raise ValueError("Final trim preview missed the hold guard")
    with (out / "destinations.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("cell", "destination"))
        for name in sorted(keep):
            for pin in sorted(sinks[name]):
                writer.writerow((name, pin))
    with (out / "selection.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("cell", "single_ns", "joint_ns", "projected_ns", "confirmed_ns", "remove"))
        for n in sorted(candidates):
            writer.writerow((n, single.get(n), joint.get(n), projected.get(n),
                             final.get(n), int(n in keep)))
    (out / "selected.txt").write_text("".join(n + "\n" for n in sorted(keep)))
