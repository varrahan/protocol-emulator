# SPDX-License-Identifier: Apache-2.0
"""Local clock wiring on the 6 x 4 placement, after the first clock route."""
from collections import Counter, defaultdict
from pathlib import Path

if __package__:
    from .clock_trim import read_tree, write_actions
else:
    from clock_trim import read_tree, write_actions


def source(tree, name):
    """Trace a branch back to the first functional gate or the input pin."""
    seen = set()
    while name != "PIN" and tree[name][0].startswith("buf_"):
        if name in seen:
            raise ValueError(f"Clock loop at {name}")
        seen.add(name)
        name = tree[name][1]
    return name


def packet_moves(tree):
    """Identify register leaves by Q net and clock gates by instance."""
    regs = {}
    for name, (cell, _, q) in tree.items():
        if cell == "dfrbpq_1" and q:
            if q in regs:
                raise ValueError(f"Duplicate register output {q}")
            regs[q] = name

    # The CRC gates sit next to seed and complement. The byte clock
    # heads to the far side of the bank and should stay on its own tap.
    seed = tree["lane1.stream.seed_gate"][1]
    byte = tree["lane1.stream.bytes_gate"][1]
    moves = [(f"lane1.stream.{gate}_gate", byte, seed) for gate in ("poly", "residue")]
    # Group the tick counters by physical location. The level and status
    # flops are on the other side of the lane 1 counter bank.
    for lane, old, new, bits in (
        (0, "state[2]", "ticks[0]", ("ticks[2]", "ticks[3]")),
        (1, "ticks[7]", "ticks[0]", ("ticks[3]", "ticks[4]", "ticks[5]")),
        (1, "ticks[0]", "ticks[7]", ("level", "problem[0]")),
        (1, "queued", "state[0]", ("state[2]", "state[4]")),
        # Shorten the byte capture branch on the literal[16] -> [8] path.
        (0, "literal[8]", "literal[16]", ("literal[26]",)),
    ):
        prefix = f"lane{lane}.stream."
        prev, target = (tree[regs[prefix + bit]][1] for bit in (old, new))
        moves.extend((regs[prefix + bit], prev, target) for bit in bits)

    fanout = Counter(parent for _, parent, _ in tree.values())
    for name, prev, target in moves:
        cell, parent, q = tree[name]
        lane = (q or name).split(".")[0]
        domain = lane + (".stream.bytes_gate" if q and ".literal[" in q else ".packet_gate")
        if (cell not in ("lgcp_1", "dfrbpq_1") or prev == target or parent != prev
                or any(not tree[n][0].startswith("buf_") or
                       source(tree, n) != domain for n in (prev, target))):
            raise ValueError(f"Unexpected packet clock at {name}")
        fanout[prev] -= 1
        fanout[target] += 1
    if any(not 1 <= fanout[n] <= 8 for _, a, b in moves for n in (a, b)):
        raise ValueError("Unexpected packet clock fanout")
    return moves


def synchronizer_leaves(tree, children):
    """Promote each pair of four-register clusters to their common x1 parent."""
    leaves = {parent for cell, parent, q in tree.values()
              if cell == "dfrbpq_1" and source(tree, parent) == "PIN"}
    parents = {tree[n][1] for n in leaves}
    if len(leaves) != 8 or len(parents) != 4:
        raise ValueError("Unexpected synchronizer tree")
    for name in leaves | parents:
        loads = children[name]
        if name in leaves:
            valid = len(loads) == 4 and all(tree[n][0] == "dfrbpq_1" for n in loads)
        else:
            valid = len(loads) == 2 and set(loads) <= leaves
        if not valid or tree[name][0] != "buf_1":
            raise ValueError(f"Unexpected synchronizer branch at {name}")
    return sorted(leaves)


def regroup(tree):
    """Make the plan and predict the full post-route clock graph."""
    expected = tree.copy()
    moves = packet_moves(tree)
    for name, _, target in moves:
        cell, _, q = tree[name]
        expected[name] = (cell, target, q)
    children = defaultdict(list)
    for name, (_, parent, _) in expected.items():
        children[parent].append(name)
    cuts = synchronizer_leaves(tree, children)
    for name in cuts:
        _, parent, _ = expected.pop(name)
        for load in children[name]:
            cell, _, q = tree[load]
            expected[load] = (cell, parent, q)

    # Only single-load packet stages. Retain the lane 0 register chain
    # for the state -> literal hold paths and all multi-tap gate drivers.
    small = []
    for name, (cell, parent, q) in tree.items():
        if cell != "buf_2" or len(children[name]) != 1:
            continue
        domain = source(tree, name)
        if domain == "lane0.packet_gate":
            if (not name.startswith("delaybuf_") or parent == domain
                    or children[name][0].startswith("clkbuf_regs_")):
                continue
        elif domain != "lane1.packet_gate" or not name.startswith(("delaybuf_", "clkbuf_regs_")):
            continue
        small.append(name)
        expected[name] = ("buf_1", parent, q)
    if len(small) != 16:
        raise ValueError("Unexpected packet balancing chains")
    return moves, cuts, sorted(small, key=lambda n: (n.startswith("clkbuf_"), n)), expected


def write_regroup(netlist, directory):
    moves, cuts, small, _ = regroup(read_tree(Path(netlist).read_text()))
    write_actions(directory, small, moves=moves, leaves=cuts)


def verify_regroup(before, after):
    moves, cuts, small, expected = regroup(before)
    if expected != after:
        bad = sorted(n for n in expected.keys() | after.keys() if expected.get(n) != after.get(n))
        raise ValueError(f"Unplanned clock regrouping at {bad[:5]}")
    print(f"Verified {len(moves)} clock moves, {len(cuts)} removed leaves and {len(small)} resizes")
    return Counter(cell for cell, _, _ in after.values() if cell.startswith("buf_"))
