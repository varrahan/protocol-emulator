# SPDX-License-Identifier: Apache-2.0
"""Share local constant-high reset drivers after placement, before final routing."""
import re

# In 1 nm DEF units. This bounds the distance between placement origins,
# independent of routing detours. Only N/FS rows in this IHP layout qualify.
MAX_DISTANCE = 18000
MAX_LOADS = 4


def clusters(locations, resets):
    """Keep each driver's own load. Prefer dense groups and short new wires."""
    candidates = []
    for owner, (driver, _) in resets.items():
        x, y = locations[driver]
        nearby = []
        for reg in resets:
            a, b = locations[reg]
            distance = abs(x - a) + abs(y - b)
            if distance <= MAX_DISTANCE:
                nearby.append((distance, reg))
        if len(nearby) < 2 or owner not in {r for _, r in nearby}:
            continue
        others = sorted((d, r) for d, r in nearby if r != owner)
        best = others[:MAX_LOADS - 1]
        candidates.append((-len(best), sum(d for d, _ in best), owner, others))

    used = set()
    for _, _, owner, others in sorted(candidates):
        if owner in used:
            continue
        loads = [r for _, r in others if r not in used][:MAX_LOADS - 1]
        if loads:
            used.update([owner, *loads])
            yield owner, loads


def plan(layout):
    text = layout.read_text()
    if "UNITS DISTANCE MICRONS 1000 ;" not in text:
        raise ValueError("Unexpected reset tie placement units")
    locations = {}
    registers = set()
    for name, kind, x, y in re.findall(
            r"^    - (\S+) sg13cmos5l_(tiehi|dfrbpq_[12]) .*?\+ PLACED \( (\d+) (\d+) \) (?:N|FS) ;",
            text, re.M):
        locations[name] = int(x), int(y)
        if kind.startswith("dfrbpq_"):
            registers.add(name)
    # Exact two-pin nets only. Exclude SRAM BIST inputs, ports, and tie lows.
    resets = {}
    for net, reg, driver in re.findall(
            r"^    - (\S+) \( (\S+) RESET_B \) \( (\S+) L_HI \) \+ USE SIGNAL", text, re.M):
        if reg not in registers or driver not in locations or driver in registers or reg in resets:
            raise ValueError(f"Unexpected constant reset connection at {reg}")
        resets[reg] = driver, net
    if not registers or registers != resets.keys():
        raise ValueError("Expected one private high tie per register before sharing")
    return resets, list(clusters(locations, resets))


def write_groups(layout, path):
    resets, groups = plan(layout)
    if not groups:
        raise ValueError("No local high ties to share")
    with path.open("w") as out:
        for owner, loads in groups:
            print(owner, *resets[owner], *(v for reg in loads for v in (reg, *resets[reg])), file=out)


def freed_sites(layout, routed=None):
    """Find reclaimed reset gaps whose two center sites are still free."""
    resets, groups = plan(layout)
    removed = sorted(resets[r][0] for _, regs in groups for r in regs)
    positions = {name: (int(x), int(y), side) for name, x, y, side in re.findall(
        r"^    - (\S+) sg13cmos5l_tiehi .*?\+ PLACED \( (\d+) (\d+) \) (N|FS) ;",
        layout.read_text(), re.M)}
    # Post-route buffers and antenna diodes can reclaim part of a removed
    # tie. Count their full widths in 480 nm sites, excluding passive fill.
    widths = {"antennanp": 3, "buf_1": 4, "buf_2": 5, "buf_4": 8}
    occupied = set()
    if routed is not None:
        for master, x, y in re.findall(
                r"^    - \S+ sg13cmos5l_(antennanp|buf_[124]) .*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)",
                routed.read_text(), re.M):
            occupied.update((int(x) + 480 * i, int(y)) for i in range(widths[master]))
    return [(x, y, side) for x, y, side in (positions[name] for name in removed)
            if (x + 480, y) not in occupied and (x + 960, y) not in occupied]


def check_spacers(layout, final):
    expected = {(x + 480, y, side) for x, y, side in freed_sites(layout, final)}
    placed = [(int(x), int(y), side) for x, y, side in re.findall(
        r"^    - RESET_GAP_\d+ sg13cmos5l_fill_2 .*?\+ PLACED \( (\d+) (\d+) \) (N|FS) ;",
        final.read_text(), re.M)]
    if not expected or len(placed) != len(expected) or set(placed) != expected:
        raise ValueError("Incorrect passive filler on a reclaimed reset site")
    print(f"Verified {len(placed)} passive reset spacers")


def connections(text):
    ties = dict(re.findall(r"^ sg13cmos5l_tiehi (\S+)\s+\(\.L_HI\((\S+)\)\);", text, re.M))
    flops = {}
    for name, body in re.findall(r"^ sg13cmos5l_dfrbpq_[12] (\S+) \(([^;]+)\);", text, re.M):
        reset, = re.findall(r"\.RESET_B\((\S+?)\)", body)
        flops[name] = reset
    return ties, flops


def check_groups(layout, initial, final):
    """Reconstruct expected reset connectivity independently of the Tcl plan file."""
    resets, groups = plan(layout)
    ties, before = connections(initial)
    if before != {reg: net for reg, (_, net) in resets.items()}:
        raise ValueError("Pre-repair resets differ between DEF and netlist")
    for driver, net in resets.values():
        if ties.get(driver) != net:
            raise ValueError(f"Missing high tie {driver}")
    expected = before.copy()
    for owner, loads in groups:
        for reg in loads:
            ties.pop(resets[reg][0])
            expected[reg] = before[owner]
    actual, after = connections(final)
    if ties != actual or after != expected:
        raise ValueError("Routed high ties or register resets differ from local plan")
    count = sum(len(loads) for _, loads in groups)
    print(f"Verified {len(after)} register resets, {count} fewer high ties in {len(groups)} groups.")
