# SPDX-License-Identifier: Apache-2.0
"""Check that the post-route ECO removed exactly the intended data delays."""
from pathlib import Path
import csv
import math
import re

if __package__:
    from .balance_hold import BYPASS, verify_balance
    from .fast_hold import REROUTE, clock_nets, verify_fast
    from .hold_recovery import protected_branches, verify_recovery
    from .margin_hold import verify_margin
else:
    from balance_hold import BYPASS, verify_balance
    from fast_hold import REROUTE, clock_nets, verify_fast
    from hold_recovery import protected_branches, verify_recovery
    from margin_hold import verify_margin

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
    pattern = re.compile(r"\bsg13cmos5l_((?:buf|inv)_\d+)\s+(\S+)\s+\(")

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
    actual = drivers(final)
    # The independent electrical repairs use x2 isolators. Check the
    # exact signal loads of the new branches separately in the final DEF.
    for name in actual.keys() - expected.keys():
        if name.startswith(("readbuf_eco_", "branchbuf_eco_")) and actual[name] == "buf_2":
            expected[name] = actual[name]
    if actual != expected:
        raise ValueError("Unexpected signal buffer or inverter changes")
    print(f"Verified {len(changes)} setup driver substitutions")


def check_branches(initial, final, added):
    """Verify the split nets preserve the original driver and every load."""
    def signals(text):
        return {net: set(re.findall(r"\( (\S+) (\S+) \)", pins))
                for net, pins in re.findall(r"^    - (\S+) ([^;]+?)\+ USE SIGNAL", text, re.M)}

    original = signals(initial)
    routed = signals(final)
    connections = {(inst, port): net for net, pins in routed.items()
                   for inst, port in pins if inst in added}
    required = {("lane0.sram_hi", "A_REN"), ("lane1.exec_gate", "GATE")}
    for name in added:
        src = connections.get((name, "A"))
        dst = connections.get((name, "X"))
        if src not in original or dst not in routed or src == dst:
            raise ValueError(f"Missing signal branch at {name}")
        loads = routed[dst] - {(name, "X")}
        restored = (routed[src] - {(name, "A")}) | loads
        if restored != original[src] or not 1 <= len(loads) <= 8:
            raise ValueError(f"Changed signal loads at {name}")
        if len(loads) == 1 and loads <= required:
            required -= loads
        elif len(loads) < 2 or not any(inst.startswith("ANTENNA_") for inst, _ in loads):
            raise ValueError(f"Unexpected signal branch at {name}")
    if required:
        raise ValueError("Missing enable isolation")
    print(f"Verified {len(added)} isolated signal branches")


def check_padding(plan, nets, guards):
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
        if (pin in expected or row["master"] != master or
                not all(map(math.isfinite, (hold, trimmed, setup))) or
                (not long and trimmed >= limit) or (stages > 1 and not long) or setup < required):
            raise ValueError(f"Invalid projected delay at {pin}")
        expected[pin] = (master, stages)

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
    for pin, (master, stages) in expected.items():
        sink = pin
        for _ in range(stages):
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
    grouped, = run.glob("*-project-routegroups/*.nl.v")
    check_setup_drivers(step, nl.read_text(), grouped.read_text())
    recovered, = run.glob("*-project-routerecovery/*.nl.v")
    verify_recovery(grouped.read_text(), recovered.read_text())
    fast, = run.glob("*-project-routefasthold/*.nl.v")
    padded, = run.glob("*-project-routemarginhold/*.nl.v")
    screen, = run.glob("*-project-marginhold/screen.rpt")
    verify_fast(recovered.read_text(), fast.read_text())
    verify_margin(fast.read_text(), padded.read_text(), screen.read_text())
    verify_balance(padded.read_text(), result.read_text())
    recovered_def, = recovered.parent.glob("*.def")
    fast_def, = fast.parent.glob("*.def")
    padded_def, = padded.parent.glob("*.def")
    prior, trimmed, frozen, routed = map(clock_nets, (recovered_def, fast_def, padded_def, final))
    count = check_clock_edits(prior, trimmed, REROUTE)
    print(f"Verified {count} clock routes across fast hold repair")
    check_clock_edits(trimmed, frozen)
    removed = {f"delaynet_{index}_clk" for index in BYPASS}
    parents = {f"delaynet_{index}_clk" for index, _ in BYPASS.values()}
    count = check_clock_edits(frozen, routed, parents, removed)
    print(f"Verified {count} unchanged clock routes across SRAM clock balancing")
    grouped_def, = grouped.parent.glob("*.def")
    initial_routes = protected_branches(grouped_def)
    final_routes = protected_branches(final)
    for name, net in initial_routes.items():
        if clock_geometry(net, False, name) != clock_geometry(final_routes[name], True, name):
            raise ValueError(f"Changed protected clock route {name}")
    print(f"Verified {len(initial_routes)} protected clock branches")
    if (not after or before - after != selected(run) or after - before != set(added)
            or not all(re.fullmatch(r"hold_guard_\d+", n) for n in added)):
        raise ValueError("Final hold repairs differ from the selected ECO")
    nets = final.read_text().split("\nNETS ")[1].split("\nEND NETS")[0]
    initial = first.read_text().split("\nNETS ")[1].split("\nEND NETS")[0]
    branches = set(re.findall(r"\bsg13cmos5l_buf_2\s+(branchbuf_eco_\d+)\s+\(", result.read_text()))
    check_branches(initial, nets, branches)
    with (step / "padding.csv").open() as f:
        check_padding(csv.DictReader(f), nets, {name: cells[name] for name in added})
    check_selection(step, before - after)
    print(f"Primary clock preserved across {len(ref[2])} route records. "
          f"Pruned {len(before-after)} of {len(before)} holds, added {len(added)}, {len(after)} remain.")
