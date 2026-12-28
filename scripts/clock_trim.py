# SPDX-License-Identifier: Apache-2.0
"""Select the low-drive clock stages and verify the routed tree against the plan."""
from collections import Counter, defaultdict
from pathlib import Path
import re

# Delay stages are numbered from each source, starting at one. Keep
# both ends at x2 so the primary net and register-tree roots stay intact.
# The second always-on cut advances the host data feeding SRAM write
# inputs by another 41 ps at fast PVT. Keep stage 10 on this branch.
BYPASS_STAGES = {"PIN": (5,), "core_gate": (5, 10),
                 "lane0.packet_gate": (5,), "lane1.packet_gate": (5,)}


def read_tree(netlist):
    """Return {name: (cell, driver, Q)} for the IHP clock network."""
    sources = {"clk": "PIN"}
    loads = {}
    inverters = {}
    for cell, name, body in re.findall(
        r"^ (?:sg13cmos5l_|RM_IHPSG13_)(\w+) (\S+)\s+\(([^;]+)\);",
        netlist.replace("\\", ""), re.M
    ):
        if cell == "lgcp_1":
            clock, output = "CLK", "GCLK"
        elif cell.startswith("dfrbpq_"):
            clock, output = "CLK", None
        elif cell.startswith("1P_"):
            clock, output = "A_CLK", None
        elif name.startswith(("clkbuf_", "delaybuf_", "clkload")):
            clock, output = "A", "X"
        elif cell.startswith("inv_"):
            # The library implements a falling-edge flop with an inverter
            # on CLK. Keep only inverters reached from a real clock sink.
            pins = dict(re.findall(r"\.(\w+)\(\s*([^\s)]+)\s*\)", body))
            if "Y" in pins:
                inverters[pins["Y"]] = (name, cell, pins["A"])
            continue
        else:
            continue
        pins = dict(re.findall(r"\.(\w+)\(\s*([^\s)]+)\s*\)", body))
        if name in loads:
            raise ValueError(f"Duplicate clock instance {name}")
        loads[name] = (cell, pins[clock], pins.get("Q"))
        if output and not name.startswith("clkload"):
            net = pins[output]
            if net in sources:
                raise ValueError(f"Multiple drivers on {net}")
            sources[net] = name
    pending = [clk for _, clk, _ in loads.values()]
    while pending:
        clk = pending.pop()
        if clk not in sources and clk in inverters:
            name, cell, parent = inverters[clk]
            sources[clk] = name
            loads[name] = (cell, parent, None)
            pending.append(parent)
    return {n: (cell, sources[clk], q) for n, (cell, clk, q) in loads.items()}


def plan(tree):
    children = defaultdict(list)
    for name, (cell, parent, _) in tree.items():
        children[parent].append(name)
        if name.startswith(("delaybuf_", "clkbuf_")):
            expected = "buf_8" if parent == "PIN" and name.startswith("clkbuf_") else "buf_2"
            if cell != expected:
                raise ValueError(f"Unexpected pre-trim clock driver {name} ({cell})")
    roots = [n for n in children["PIN"] if n.startswith("clkbuf_")]
    if len(roots) != 1:
        raise ValueError("Expected one primary x8 driver")

    # Only cut serial balancing stages feeding register trees. In
    # particular, never bypass a driver on the way to a gate or SRAM.
    chains = {}
    for name in tree:
        if not name.startswith("clkbuf_regs_"):
            continue
        node = tree[name][1]
        stages = []
        while node.startswith("delaybuf_"):
            if node in stages or len(children[node]) != 1:
                raise ValueError(f"Expected a serial balancing chain at {node}")
            stages.append(node)
            node = tree[node][1]
        if node in BYPASS_STAGES:
            if node in chains or len(stages) <= max(BYPASS_STAGES[node]):
                raise ValueError(f"Unexpected balancing chain on {node}")
            chains[node] = stages[::-1]
    if chains.keys() != BYPASS_STAGES.keys():
        raise ValueError("Missing register clock chain")
    bypass = {chains[root][stage-1] for root, stages in BYPASS_STAGES.items()
              for stage in stages}
    small = {n for chain in chains.values() for n in chain[1:-1]}

    for name, (_, parent, _) in tree.items():
        if not name.startswith(("clkbuf_", "delaybuf_")) or not children[name]:
            continue
        source = parent
        seen = {name}
        while source.startswith(("clkbuf_", "delaybuf_")):
            if source in seen:
                raise ValueError(f"Clock loop at {source}")
            seen.add(source)
            source = tree[source][1]
        loads = children[name]
        if name.startswith("delaybuf_"):
            # Also reduce drive inside unbranched shared balancing runs.
            if (source == "core_gate" and parent.startswith("delaybuf_")
                    and len(loads) == 1 and loads[0].startswith("delaybuf_")):
                small.add(name)
            continue
        if parent == "PIN":
            continue
        # Only the always-on and shared register trees get smaller
        # internal buffers. Keep the branches driving the ICGs at x2.
        if source == "PIN" and len(loads) <= 4:
            small.add(name)
        if source == "core_gate" and "_regs" in name and len(loads) <= 4:
            small.add(name)

        outputs = [tree[t] for t in loads if not t.startswith("clkload")]
        if not outputs or not all(cell.startswith("dfrbpq_") for cell, _, _ in outputs):
            continue
        # The four-bank layout was screened up to the CTS cluster size.
        # Count dummy loads. Never apply this leaf rule to a gate or SRAM.
        if len(loads) <= 7:
            small.add(name)
    small -= bypass
    return sorted(bypass), sorted(small)


def launch_taps(tree):
    """Advance only lane 1's long SNI output paths by two CTS levels.

    Its falling-edge cells have input slack to spare. Keep both inverters
    on the same packet register tree and preserve every rising-edge sink.
    """
    taps = {}
    for _, inv, q in tree.values():
        if q not in ("lane1.stream.sni_enable", "lane1.stream.sni_data"):
            continue
        cell, node, _ = tree[inv]
        if not cell.startswith("inv_"):
            raise ValueError(f"Missing SNI inverter for {q}")
        while node.startswith("clkbuf_") and not node.startswith("clkbuf_regs_"):
            node = tree[node][1]
        if not node.startswith("clkbuf_regs_"):
            raise ValueError(f"Missing SNI register clock root for {q}")
        taps[inv] = node
    return taps


def write_plan(netlist, directory):
    tree = read_tree(Path(netlist).read_text())
    bypass, small = plan(tree)
    (Path(directory) / "launch_taps.txt").write_text("".join(
        f"{inv} {src}\n" for inv, src in sorted(launch_taps(tree).items())))
    for filename, names in (("bypass.txt", bypass), ("resize.txt", small)):
        (Path(directory) / filename).write_text("".join(name + "\n" for name in names))


def verify(before, after, *, launch_eco=False):
    """Require exactly the planned substitutions and bypasses."""
    bypass, small = plan(before)
    expected = before.copy()
    for inv, source in launch_taps(before).items():
        expected[inv] = (before[inv][0], source, None)
    for name in bypass:
        del expected[name]
    for name, (cell, driver, q) in expected.items():
        if driver in bypass:
            driver = before[driver][1]
        expected[name] = ("buf_1" if name in small else cell, driver, q)
    if launch_eco:
        for lane in ("lane0", "lane1"):
            for signal in ("sni_data", "sni_enable"):
                (inv,) = (parent for _, parent, q in before.values()
                          if q == f"{lane}.stream.{signal}")
                if not before[inv][0].startswith("inv_"):
                    raise ValueError(f"Missing launch inverter at {lane}.{signal}")
                expected[inv] = before[inv][0], f"{lane}.packet_gate", None
        for name in ("clkbuf_leaf_1_core_clk", "clkbuf_1_1_1_core_clk"):
            cell, parent, q = expected[name]
            if cell != "buf_2":
                raise ValueError(f"Unexpected SNI branch drive at {name}")
            expected[name] = "buf_4", parent, q
    if expected != after:
        bad = sorted(n for n in expected.keys() | after.keys() if expected.get(n) != after.get(n))
        raise ValueError(f"Unplanned clock tree changes at {bad[:5]}")
    return Counter(cell for cell, _, _ in after.values() if cell.startswith("buf_"))
