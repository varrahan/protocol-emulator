# SPDX-License-Identifier: Apache-2.0
"""Reduce active clock capacitance after the first Revision 6 clock route."""
from collections import Counter
from pathlib import Path

if __package__:
    from .clock_trim import read_tree
else:
    from clock_trim import read_tree


def delay(n):
    return f"delaybuf_{n}_clk"


def domain(tree, n):
    seen = set()
    while n != "PIN" and tree[n][0].startswith("buf_"):
        if n in seen:
            raise ValueError(f"Clock loop at {n}")
        seen.add(n)
        n = tree[n][1]
    return n


def compact(tree):
    """Generate a constrained edit list and the complete expected clock tree."""
    counts = Counter(p for _, p, _ in tree.values())
    wait, = [n for n, (_, _, q) in tree.items() if q == "waiting"]
    node = tree[wait][1]
    remove = []
    while node != "core_gate":
        kind, parent, q = tree[node]
        if counts[node] != 1 or kind not in ("buf_1", "buf_2") or q:
            raise ValueError("Wait clock branch is not private")
        remove.append(node)
        node = parent
    if len(remove) != 21 or remove[-1] != delay(99):
        raise ValueError("Unexpected wait clock branch")
    # Move the single register to a nearby gated trunk. The new tap
    # still sees exactly the same rising edges, including the wake edge.
    moves = {wait: (remove[0], "clkbuf_1_1_0_core_clk"),
             delay(77): (delay(89), "clkbuf_1_0_1_core_clk"),
             "clkbuf_leaf_3_core_clk": ("clkbuf_1_1_1_core_clk", "clkbuf_1_1_0_core_clk")}
    # Ordered downstream first. Never remove a tapped stage.
    remove += [delay(i) for i in (145, 144, 143, 142, 86, 37, 30, 29, 5, 4, 11, 14, 98, 90)]
    remove += [delay(i) for i in (26, 25, 24, 22, 18, 44, 43, 51, 50, 49, 61, 59, 56, 54)]
    sizes = {"clkbuf_1_0_0_core_clk": (4, 2), "clkbuf_regs_2_clk": (2, 1),
             "clkbuf_regs_3_clk": (2, 1), delay(89): (8, 4), "clkbuf_leaf_4_core_clk": (8, 4),
             "clkbuf_1_1_1_core_clk": (8, 4)}
    expected = tree.copy()
    for n, (old, new) in moves.items():
        kind, driver, q = tree[n]
        if driver != old or new in remove or not tree[new][0].startswith("buf_"):
            raise ValueError(f"Unexpected clock tap at {n}")
        expected[n] = kind, new, q
    for n in remove:
        kind, parent, q = expected.pop(n)
        if (not kind.startswith("buf_") or q or parent == "PIN" or counts[n] != 1):
            raise ValueError(f"Unexpected clock buffer {n}")
        for child, (k, driver, net) in expected.items():
            if driver == n:
                expected[child] = k, parent, net
    for n, (old, new) in sizes.items():
        kind, driver, q = expected[n]
        if kind != f"buf_{old}" or not 0 < new < old:
            raise ValueError(f"Unexpected clock driver {n}")
        expected[n] = f"buf_{new}", driver, q
    changes = []
    for n, (k, parent, q) in expected.items():
        if domain(tree, tree[n][1]) != domain(expected, parent):
            raise ValueError(f"Clock domain changed at {n}")
        if parent != tree[n][1]:
            if k.startswith("buf_"):
                port = "A"
            elif n == wait:
                port = "CLK"
            else:
                raise ValueError(f"Unexpected clock sink {n}")
            changes.append((n, port, tree[n][1], parent))
    return changes, remove, sizes, expected


def write_compact(netlist, directory):
    changes, remove, sizes, _ = compact(read_tree(Path(netlist).read_text()))
    directory = Path(directory)
    with (directory / "edits.txt").open("w") as out:
        for row in changes:
            print("move", *row, file=out)
        for n in remove:
            print("remove", n, file=out)
        for n, pair in sizes.items():
            print("size", n, *pair, file=out)


def verify_compact(before, after):
    changes, remove, sizes, expected = compact(before)
    if expected != after:
        bad = sorted(n for n in expected.keys() | after.keys() if expected.get(n) != after.get(n))
        raise ValueError(f"Unplanned clock edit at {bad[:5]}")
    print(f"Verified {len(changes)} clock connections, {len(remove)} cuts and {len(sizes)} resizes")
    return Counter(k for k, _, _ in after.values() if k.startswith("buf_"))


def verify_connectivity(original, edited):
    """Allow only planned clock-pin and buffer edits in the unpowered netlist."""
    if __package__:
        from .hold_recovery import cells
    else:
        from hold_recovery import cells
    old = cells(original)
    changes, remove, sizes, _ = compact(read_tree(original))
    for name, port, source, target in changes:
        pins = old[name][1]
        if pins[port] != old[source][1]["X"]:
            raise ValueError(f"Unexpected clock pin {name}/{port}")
        pins[port] = old[target][1]["X"]
    for name in remove:
        del old[name]
    for name, (_, size) in sizes.items():
        old[name] = f"buf_{size}", old[name][1]
    new = cells(edited)
    if old != new:
        bad = sorted(n for n in old.keys() | new.keys() if old.get(n) != new.get(n))
        raise ValueError(f"Unexpected cell or signal change at {bad[:5]}")
