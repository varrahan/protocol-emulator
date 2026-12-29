# SPDX-License-Identifier: Apache-2.0
"""Check that the post-route ECO removed exactly the intended data delays."""
from pathlib import Path
import csv
import math
import re

if __package__:
    from .fast_hold import clock_nets
    from .margin_hold import check_pad_tracks, fifo_readings, margin_reports, verify_margin
else:
    from fast_hold import clock_nets
    from margin_hold import check_pad_tracks, fifo_readings, margin_reports, verify_margin

GUARD_NS = 0.110
# Keep additional margin for estimating a post-trim layout on pre-trim RC.
PREVIEW_NS = GUARD_NS + 0.060


def primary_net(path):
    text = Path(path).read_text().split("\nNETS ")[1]
    return re.search(r"^    - clk (.*?);", text, re.M | re.S)[1]


def write_patches(layout, out):
    # The Tcl decoder cannot return the four int& arguments of getRect.
    # OpenDB emits DEF patch offsets in the same order as the dbWire.
    offsets = re.findall(r"\bRECT \( ([-\d ]+) \)", primary_net(layout))
    out.write_text("\n".join(offsets))


def clock_route(path, fixed=True):
    return clock_geometry(primary_net(path), fixed, "Primary clock")


def clock_geometry(net, fixed, name):
    # OpenDB may emit the paths in a different order. Keep duplicates,
    # layers, coordinates, via names, taper flags, NDR and load identities.
    header, kind, route = re.split(r"\+ (ROUTED|FIXED) ", net, maxsplit=1)
    if fixed and kind != "FIXED":
        raise ValueError(f"{name} is not fixed")
    pins, rules = header.split("+ USE CLOCK")
    return (sorted(re.findall(r"\( .*? \)", pins)), rules.strip(),
            sorted(" ".join(p.split()) for p in re.split(r"\s+NEW ", route)))


def selected(run):
    step, = run.glob("*-project-prunehold")
    names = (step / "selected.txt").read_text().split()
    if not names or len(set(names)) != len(names) or not all(re.fullmatch(r"hold\d+", n) for n in names):
        raise ValueError("Invalid hold selection")
    return set(names)


def check_selection(step, removed):
    """Check the screen independently of the physical cell names in the DEF."""
    touched = set()
    owners = set()
    with (step / "destinations.csv").open() as f:
        for row in csv.DictReader(f):
            pin = row["destination"]
            if not pin or pin in touched:
                raise ValueError(f"Invalid or repeated hold destination {pin}")
            touched.add(pin)
            owners.add(row["cell"])
    screened = set()
    with (step / "selection.csv").open() as f:
        for row in csv.DictReader(f):
            if row["remove"] == "1":
                scores = [float(row[key]) for key in ("single_ns", "joint_ns", "confirmed_ns")]
                if not all(math.isfinite(s) and s >= GUARD_NS for s in scores):
                    raise ValueError(f"Hold guard failed for {row['cell']}")
                projected = float(row["projected_ns"])
                if not math.isfinite(projected) or projected < PREVIEW_NS:
                    raise ValueError(f"Trimmed-clock screen failed for {row['cell']}")
                screened.add(row["cell"])
    if owners != removed or screened != removed:
        raise ValueError("Hold selection and destination reports disagree")
    print(f"Verified {len(touched)} distinct destinations at the {GUARD_NS*1000:g} ps screen.")


def check_setup_drivers(step, initial, final):
    """Check all signal repeater substitutions, including unexpected changes."""
    pattern = re.compile(
        r"\bsg13cmos5l_((?:buf|inv|nor2b?|nor3|nor4|nand2b?|and[234]|or[234]|mux2|a21oi?)_\d+)"
        r"\s+(\S+)\s+\(")

    def drivers(text):
        # CTS names containing a hierarchy separator are escaped in Verilog.
        # check_clock_buffers verifies the whole clock tree independently.
        return {n.lstrip("\\"): cell for cell, n in pattern.findall(text)
                if not n.lstrip("\\").startswith(("clkbuf_", "delaybuf_", "clkload"))}

    expected = drivers(initial)
    changes = (step / "setup.txt").read_text().splitlines()
    for row in changes:
        name, kind, size = row.split()
        if size not in {"2", "4"} or expected.get(name) != f"{kind}_1":
            raise ValueError(f"Invalid setup substitution at {name}")
        expected[name] = f"{kind}_{size}"
    launch = step / "launch.txt"
    if launch.exists():
        for row in launch.read_text().splitlines():
            name, drive = row.split()
            if drive not in {"1", "2"} or expected.get(name) != f"buf_{drive}":
                raise ValueError(f"Invalid SNI substitution at {name}")
            expected[name] = f"buf_{int(drive) * 2}"
    actual = drivers(final)
    # The independent electrical repairs use x2 isolators. Check the
    # exact signal loads of the new branches separately in the final DEF.
    for name in actual.keys() - expected.keys():
        if name.startswith(("readbuf_eco_", "branchbuf_eco_")) and actual[name] == "buf_2":
            expected[name] = actual[name]
    if actual != expected:
        raise ValueError("Unexpected signal buffer or inverter changes")
    print(f"Verified {len(changes)} setup driver substitutions")


def check_branches(initial, final, added, guards=()):
    """Verify the split nets preserve the original driver and every load."""
    def signals(text):
        return {net: set(re.findall(r"\( (\S+) (\S+) \)", pins))
                for net, pins in re.findall(r"^    - (\S+) ([^;]+?)\+ USE SIGNAL", text, re.M)}

    original = signals(initial)
    routed = signals(final)
    tracked = added | set(guards)
    connections = {(inst, port): net for net, pins in routed.items()
                   for inst, port in pins if inst in tracked}
    isolated = {}
    required = {("lane0.sram_hi", "A_REN"), ("lane1.exec_gate", "GATE")}
    for name in added:
        load = (name, "A")
        src = connections.get(load)
        dst = connections.get((name, "X"))
        # The SRAM enable can already have a private timing guard when
        # the branch is split. Walk through only a verified series chain.
        seen = set()
        while src in routed and src not in original:
            other = routed[src] - {load}
            if len(other) != 1:
                raise ValueError(f"Shared timing guard at {name}")
            driver, port = next(iter(other))
            if driver not in guards or port != "X" or driver in seen:
                raise ValueError(f"Unexpected timing guard at {name}")
            seen.add(driver)
            load = (driver, "A")
            src = connections.get(load)
        if src not in original or dst not in routed or src == dst:
            raise ValueError(f"Missing signal branch at {name}")
        loads = routed[dst] - {(name, "X")}
        restored = (routed[src] - {load}) | loads
        if restored != original[src] or not 1 <= len(loads) <= 8:
            raise ValueError(f"Changed signal loads at {name}")
        if len(loads) == 1 and loads <= required:
            if seen:
                isolated["/".join(next(iter(loads)))] = name + "/A"
            required -= loads
        elif len(loads) < 2 or not any(inst.startswith("ANTENNA_") for inst, _ in loads):
            raise ValueError(f"Unexpected signal branch at {name}")
    if required:
        raise ValueError("Missing enable isolation")
    print(f"Verified {len(added)} isolated signal branches")
    return isolated


def fifo_padding(report, slow_report=None):
    """Reserve hold on the two routes without spending their entire setup slack.

    A local sd1 delay is about 78 ps at FF. Use one sd3 in place of
    three sd1 cells, and budget 100 ps of setup per unit. Final checks
    still use the real routed slacks at all three corners.
    """
    views = fifo_readings(report)
    # A different, slower launch may also reach this data pin. Preserve
    # the same slow-corner setup budget as the general hold planner.
    setup = {pin: float(v) for pin, v in re.findall(
        r"^D_MARGIN (\S+) \S+ (\S+)", slow_report or "", re.M)}
    plan = {}
    for name, target, floor in (("RX0-TX1", .475, 14.39), ("RX1-TX0", .655, 14.69)):
        low, high = views[name]
        for reg, value in low.items():
            need = math.ceil((target - value) / .078)
            units = min(need, math.floor((high[reg] - floor) / .100))
            if units > 0:
                long, short = divmod(units, 3)
                chain = ["sg13cmos5l_dlygate4sd3_1"] * long + ["sg13cmos5l_dlygate4sd1_1"] * short
                pin = reg + "/D"
                if slow_report is not None:
                    if pin not in setup or not math.isfinite(setup[pin]):
                        raise ValueError(f"Missing slow FIFO setup at {pin}")
                    chain = chain[:max(0, 1 + math.floor((setup[pin] - 2.65) / .75))]
                if chain:
                    plan[pin] = chain
    return plan


def check_padding(plan, nets, guards, fifo=None, isolated=None):
    """Match each routed delay output to its planned register or SRAM pin."""
    expected = {}
    for row in plan:
        pin = row["pin"]
        hold, trimmed, setup = (float(row[k]) for k in
                                ("min_hold_ns", "trim_hold_ns", "trim_setup_ns"))
        long = hold < 0.090
        stages = 1 + sum(trimmed < threshold for threshold in (-0.075, -0.260, -0.460))
        required = 2.65 + (stages - 1) * 0.75 if long else 2.25
        limit = 0.210 if ".sram_" in pin else 0.170
        master = "sg13cmos5l_dlygate4sd3_1" if long else "sg13cmos5l_dlygate4sd1_1"
        if fifo and pin in fifo:
            chain = fifo[pin]
            if (pin in expected or row["master"].split() != chain or
                    not all(map(math.isfinite, (hold, trimmed, setup))) or
                    setup < 2.65 + (len(chain) - 1) * 0.75):
                raise ValueError(f"Invalid FIFO guard at {pin}")
            expected[pin] = chain
            continue
        if (pin in expected or row["master"] != master or
                not all(map(math.isfinite, (hold, trimmed, setup))) or
                (not long and trimmed >= limit) or (stages > 1 and not long) or setup < required):
            raise ValueError(f"Invalid projected delay at {pin}")
        expected[pin] = [master] * stages
    if fifo and not fifo.keys() <= expected.keys():
        raise ValueError("Missing FIFO guard")

    # Index each delay by its sole sink. Walk back from the protected
    # pin to verify both the length and the cell types on each branch.
    upstream = {}
    for net in nets.split("\n    - "):
        header = net.split("+", 1)[0]
        if "hold_guard_" not in header:
            continue
        pins = re.findall(r"\( (\S+) (\S+) \)", header)
        for name, term in pins:
            if name not in guards or term != "X":
                continue
            sinks = [f"{inst}/{port}" for inst, port in pins
                     if inst != name and not inst.startswith("ANTENNA_")]
            if len(sinks) != 1 or sinks[0] in upstream:
                raise ValueError(f"Unexpected routed delay at {name}")
            upstream[sinks[0]] = name
    seen = set()
    for pin, chain in expected.items():
        sink = (isolated or {}).get(pin, pin)
        for master in reversed(chain):
            name = upstream.pop(sink, None)
            if name is None:
                raise ValueError(f"Incomplete routed delay coverage at {pin}")
            if name in seen or guards[name] != master:
                raise ValueError(f"Unexpected routed delay at {name}")
            seen.add(name)
            sink = name + "/A"
    if upstream or seen != guards.keys():
        raise ValueError("Incomplete routed delay coverage")
    print(f"Verified {len(seen)} delay cells and their destination pins")


def check_clock_edits(before, after, allowed=(), removed=()):
    if set(after) != set(before) - set(removed) or not set(removed) <= before.keys():
        raise ValueError("Unexpected clock net set after hold repair")
    if not set(allowed) <= after.keys():
        raise ValueError("Missing permitted clock route")
    for name in after.keys() - set(allowed):
        if clock_geometry(before[name], False, name) != clock_geometry(after[name], True, name):
            raise ValueError(f"Hold repair changed protected clock route {name}")
    return len(after) - len(allowed)


def check_margin(run, final):
    """Match both sides of each added delay to the original driver and sink."""
    step, = run.glob("*-project-padhold")
    original, = run.glob("*-project-routeclocks/*.def")
    names = (step / "added.txt").read_text().split()
    targets = (step / "targets.txt").read_text().split()
    if (len(names) != len(targets) or len(set(names)) != len(names)
            or len(set(targets)) != len(targets)
            or not all(re.fullmatch(r"hold_margin_\d+", n) for n in names)):
        raise ValueError("Invalid post-trim hold selection")

    def signals(path):
        nets = path.read_text().split("\nNETS ")[1].split("\nEND NETS")[0]
        for header in re.findall(r"^    - \S+ (.*?)\+ USE SIGNAL", nets, re.M):
            yield {f"{cell}/{pin}" for cell, pin in re.findall(r"\( (\S+) (\S+) \)", header)}

    wanted = set(targets)
    drivers = {}
    for pins in signals(original):
        for target in pins & wanted:
            if len(pins) != 2 or target in drivers:
                raise ValueError(f"Shared or duplicate hold target {target}")
            drivers[target], = pins - {target}
    if drivers.keys() != wanted:
        raise ValueError("Missing original post-trim hold target")
    links = {}
    for pins in signals(final):
        for pin in pins:
            if pin.startswith("hold_margin_"):
                if len(pins) != 2 or pin in links:
                    raise ValueError(f"Invalid post-trim connection at {pin}")
                links[pin], = pins - {pin}
    if set(links) != {f"{n}/{p}" for n in names for p in ("A", "X")} or {
        links[n + "/X"]: links[n + "/A"] for n in names
    } != drivers:
        raise ValueError("Post-trim hold repair changed a data path")
    return set(names)


def check_eco(run):
    first, = run.glob("*-openroad-detailedrouting/*.def")
    final, = run.glob("final/def/*.def")
    ref = clock_route(first, fixed=False)
    if ref != clock_route(final):
        raise ValueError("Primary clock routing changed during the ECO")
    nl, = run.glob("*-openroad-detailedrouting/*.nl.v")
    result, = run.glob("final/nl/*.nl.v")
    pattern = re.compile(r"\b(sg13cmos5l_dlygate4sd[13]_1)\s+(hold\w+)\s+\(")
    before = {name for _, name in pattern.findall(nl.read_text())}
    cells = {name: master for master, name in pattern.findall(result.read_text())}
    after = set(cells)
    step, = run.glob("*-project-prunehold")
    added = (step / "added.txt").read_text().split() if (step / "added.txt").exists() else []
    # Only placement-independent repairs run on the combined netlist.
    # Verify the data sizing before any subsequent hold buffers are added.
    pruned, = run.glob("*-project-routepruned/*.nl.v")
    check_setup_drivers(step, nl.read_text(), pruned.read_text())
    trimmed, = run.glob("*-project-routecore/*.nl.v")
    screen, = run.glob("*-project-marginhold")
    verify_margin(trimmed.read_text(), result.read_text(), margin_reports(screen))
    trimmed_def, = trimmed.parent.glob("*.def")
    count = check_clock_edits(clock_nets(trimmed_def), clock_nets(final))
    print(f"Verified {count} unchanged clock routes across margin repair")
    if (not after or before - after != selected(run) or after - before != set(added)
            or not all(re.fullmatch(r"hold_guard_\d+", n) for n in added)):
        raise ValueError("Final hold repairs differ from the selected ECO")
    final_layout = final.read_text()
    check_pad_tracks(final_layout)
    nets = final_layout.split("\nNETS ")[1].split("\nEND NETS")[0]
    initial = first.read_text().split("\nNETS ")[1].split("\nEND NETS")[0]
    branches = set(re.findall(r"\bsg13cmos5l_buf_2\s+(branchbuf_eco_\d+)\s+\(", result.read_text()))
    isolated = check_branches(initial, nets, branches, set(added))
    with (step / "padding.csv").open() as f:
        fast, = step.glob("guard-*fast*.rpt")
        slow, = step.glob("guard-*slow*.rpt")
        check_padding(csv.DictReader(f), nets, {name: cells[name] for name in added},
                      fifo_padding(fast.read_text(), slow.read_text()), isolated)
    check_selection(step, before - after)
    print(f"Primary clock preserved across {len(ref[2])} route records. "
          f"Pruned {len(before-after)} of {len(before)} holds, added {len(added)}, {len(after)} remain.")
