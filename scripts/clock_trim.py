# SPDX-License-Identifier: Apache-2.0
"""Select the low-drive clock stages and verify the routed tree against the plan."""
from collections import Counter, defaultdict
from pathlib import Path
import re

# Delay stages are numbered from each source, starting at one. Keep the
# primary net driver and the first stage on that net intact.
# Keep the older register-only plan for layouts without the interface gate.
BYPASS_STAGES = {"PIN": (5,), "core_gate": (5, 10),
                 "lane0.packet_gate": (5,), "lane1.packet_gate": (5,)}


def read_tree(netlist):
    """Return {name: (cell, driver, Q)} for the IHP clock network."""
    sources = {"clk": "PIN"}
    loads = {}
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
    return {n: (cell, sources[clk], q) for n, (cell, clk, q) in loads.items()}


def shared_cuts(tree, children):
    """Advance the four long core branches together and keep every gate tap."""
    cuts = set()
    for start, (_, parent, _) in tree.items():
        if not start.startswith("delaybuf_") or not parent.startswith("clkbuf_"):
            continue
        source = parent
        seen = set()
        while source.startswith(("clkbuf_", "delaybuf_")):
            if source in seen:
                raise ValueError(f"Clock loop at {source}")
            seen.add(source)
            source = tree[source][1]
        if source != "core_gate":
            continue
        chain = [start]
        while len(children[chain[-1]]) == 1:
            nxt, = children[chain[-1]]
            if not nxt.startswith("delaybuf_"):
                break
            chain.append(nxt)
        # Match two cuts on each long core run. Advance the shorter
        # SRAM/timing spine by one more stage to protect the slow read
        # paths to the context and execution trees. Never cut a tap.
        if len(chain) >= 6:
            cuts.update((chain[2], chain[4]))
        elif len(chain) == 3 and any(n.endswith(".timing_gate") for n in children[chain[-1]]):
            cuts.add(chain[1])
    if len(cuts) != 9:
        raise ValueError("Expected four matched core branches and one timing spine")
    return cuts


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

    # Identify serial balancing stages feeding register trees.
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
    # With the interface gate, the core clock drives only child gates.
    # Older layouts also have a directly clocked core register tree.
    expected_chains = set(BYPASS_STAGES)
    if "interface_gate" in tree:
        expected_chains.remove("core_gate")
    if chains.keys() != expected_chains:
        raise ValueError("Missing register clock chain")
    bypass = {chain[stage-1] for root, chain in chains.items()
              for stage in BYPASS_STAGES[root]}
    if "interface_gate" in tree:
        # Match the earlier launch from the synchronizers to the earlier
        # capture on both lanes. Screen the combined change before pruning.
        if len(chains["PIN"]) <= 13:
            raise ValueError("Short synchronizer balancing chain")
        bypass.update((chains["PIN"][9], chains["PIN"][12]))
        bypass.update(shared_cuts(tree, children))
    small = {n for chain in chains.values() for n in chain[1:-1]}
    if "interface_gate" in tree:
        # This tail has a single load, the always-on register-tree buffer.
        small.add(chains["PIN"][-1])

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
            # Include the head of a series run, but never a tap or a
            # driver connected directly to a gate or memory clock pin.
            if (source == "core_gate" and (parent.startswith("delaybuf_") or
                    ("interface_gate" in tree and parent.startswith("clkbuf_")))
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


def write_plan(netlist, directory):
    bypass, small = plan(read_tree(Path(netlist).read_text()))
    for filename, names in (("bypass.txt", bypass), ("resize.txt", small)):
        (Path(directory) / filename).write_text("".join(name + "\n" for name in names))


def verify(before, after):
    """Require exactly the planned substitutions and bypasses."""
    bypass, small = plan(before)
    expected = before.copy()
    for name in bypass:
        del expected[name]
    for name, (cell, driver, q) in expected.items():
        if driver in bypass:
            driver = before[driver][1]
        expected[name] = ("buf_1" if name in small else cell, driver, q)
    if expected != after:
        bad = sorted(n for n in expected.keys() | after.keys() if expected.get(n) != after.get(n))
        raise ValueError(f"Unplanned clock tree changes at {bad[:5]}")
    return Counter(cell for cell, _, _ in after.values() if cell.startswith("buf_"))
