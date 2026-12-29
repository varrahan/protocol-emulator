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

# These shared taps have headroom for x1 drive on the two-row layout.
# Leave the read paths on the far side of the upper bank at x2.
COMPACT_TAPS = {"lane0.sram_lo_gate", "lane0.sram_hi_gate", "lane0.rxq.store_gate",
                "lane0.txq.store_gate", "lane0.loader_gate", "lane0.exec_gate", "interface_gate"}

# On the extracted 6 x 4 wait-tree placement the slow setup paths into
# the falling-edge SNI flops start at the loader and packet configuration.
# Advance those launches along with the output tap. Leave the pin clock
# and the primary x8 driver intact. These are final drive strengths.
WAIT_CLOCK = {
    "clkbuf_1_0__f_clk": 4, "clkbuf_0_core_clk": 4,
    "clkbuf_1_0_0_core_clk": 4, "clkbuf_1_0_1_core_clk": 4,
    "delaybuf_86_clk": 8, "delaybuf_89_clk": 8, "clkbuf_leaf_4_core_clk": 8,
    "clkbuf_1_1_1_core_clk": 8, "clkbuf_leaf_3_core_clk": 4,
    "clkbuf_4_14_0_lane0.loader_clk": 4, "clkbuf_4_7__f_lane0.stream.setup_clk": 2,
}
# Only data repeaters. The last three feed the SRAM address and reset paths.
WAIT_DATA = {"fanout1396": 4, "fanout1672": 2, "fanout1400": 2,
             "wire6956": 2, "wire7056": 4, "fanout2207": 4}


def wait_drives(tree):
    if not any(q == "waiting" for _, _, q in tree.values()):
        return {}
    if any(n not in tree or tree[n][0] != "buf_2" for n in WAIT_CLOCK):
        raise ValueError("Recheck the Revision 6 SNI clock repeater plan")
    return WAIT_CLOCK


def verify_signal_sizes(before, after):
    """Check both incident nets on each of the six resized data repeaters."""
    if not wait_drives(read_tree(before)):
        return
    if __package__:
        from .hold_recovery import cells
    else:
        from hold_recovery import cells
    old, new = cells(before), cells(after)
    for n, size in WAIT_DATA.items():
        kind, pins = old[n]
        if kind != "buf_1" or pins.keys() != {"A", "X"} or new[n] != (f"buf_{size}", pins):
            raise ValueError(f"Unexpected Revision 6 signal repeater at {n}")


def read_tree(netlist):
    """Return {name: (cell, driver, Q)} for the IHP clock network."""
    sources = {"clk": "PIN"}
    loads = {}
    inverters = {}
    for cell, name, body in re.findall(
        r"^[ \t]+(?:sg13cmos5l_|RM_IHPSG13_)(\w+) (\S+)\s+\(([^;]+)\);",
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


def shared_cuts(tree, children):
    """Return core bypasses, synchronizer indices and the compact-tree flag."""
    trunks, spines, branches = [], [], {}
    for start, (_, parent, _) in tree.items():
        if not start.startswith("delaybuf_"):
            continue
        tapped = parent.startswith("delaybuf_") and len(children[parent]) > 1
        if not tapped and not parent.startswith("clkbuf_"):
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
        sinks = children[chain[-1]]
        if tapped:
            for gate in ("lane0.sram_lo_gate", "lane0.txq.store_gate",
                         "lane1.sram_lo_gate", "lane1.sram_hi_gate"):
                if gate in sinks:
                    branches[gate] = chain
        elif (len(chain) == 2 and len(sinks) == 1 and sinks[0].startswith("clkbuf_")
              and "lane1.context_gate" in children[sinks[0]]):
            branches["lane1.context_gate"] = chain
        elif len(chain) >= 6:
            trunks.append(chain)
        elif len(chain) == 3 and any(n.endswith(".timing_gate") for n in sinks):
            spines.append(chain)
        elif len(chain) == 3 and "lane0.packet_gate" in sinks:
            branches["lane0.packet_gate"] = chain

    # Keep the original 8x4 plan. On 6x4 the two long trunks feed
    # the lanes. Match their advance on the shared FIFO/interface path,
    # and give both SRAM launch paths one additional stage of lead.
    if len(trunks) == 4 and len(spines) == 1:
        cuts = {c[i] for c in trunks for i in (2, 4)} | {spines[0][1]}
        return cuts, (9, 12), False
    if (len(spines) == 1 and sorted(map(len, trunks)) == [10, 10]
            and {g: len(c) for g, c in branches.items()} == {
                "lane0.packet_gate": 3, "lane0.txq.store_gate": 8, "lane0.sram_lo_gate": 3,
                "lane1.sram_lo_gate": 2, "lane1.sram_hi_gate": 2, "lane1.context_gate": 2}):
        # These are entirely serial inside each run. Retain both ends
        # so no gate tap or external driver is merged into another net.
        cuts = {stage for c in trunks for stage in c[1:-1]}
        cuts.update(branches["lane0.txq.store_gate"][1:-1])
        cuts.update((branches["lane0.packet_gate"][1], branches["lane0.sram_lo_gate"][1],
                     branches["lane1.sram_lo_gate"][1], branches["lane1.sram_hi_gate"][1]))
        cuts.add(branches["lane1.context_gate"][1])
        cuts.add(spines[0][1])
        return cuts, (2, 6, 8, 10, 12, 14, 16, 18, 19), True
    raise ValueError("Unexpected matched core branches or timing spine")


def wait_cuts(tree, children, chains):
    """Advance matched core, wait and always-on trees on the 6x4 R6 tile."""
    runs = []
    for start, (_, parent, _) in tree.items():
        if not start.startswith("delaybuf_") or not parent.startswith(("delaybuf_", "clkbuf_")):
            continue
        if parent.startswith("delaybuf_") and len(children[parent]) == 1:
            continue
        source = parent
        seen = {start}
        while source.startswith(("delaybuf_", "clkbuf_")):
            if source in seen:
                raise ValueError(f"Clock loop at {source}")
            seen.add(source)
            source = tree[source][1]
        if source != "core_gate":
            continue
        run = [start]
        while len(children[run[-1]]) == 1:
            nxt, = children[run[-1]]
            if not nxt.startswith("delaybuf_"):
                break
            run.append(nxt)
        if len(run) >= 9 or (len(run) == 4 and tree["lane0.packet_gate"][1] in children[run[-1]]):
            runs.append(run)
    # One common context trunk, the interface, the shared packet tap
    # and two lane 0 branches. Advance the SNI launch while keeping the
    # total advance of each lane 0 capture branch at seven stages.
    # Preserve the first and last driver on every run, plus all taps.
    if (sorted(map(len, runs)) != [4, 9, 9, 13, 13] or
            [len(chains[k]) for k in ("PIN", "core_gate")] != [22, 26]):
        raise ValueError("Unexpected Revision 6 balancing branches")
    packet, = (run for run in runs if len(run) == 4)
    interface, = (run for run in runs if "interface_gate" in children[run[-1]])
    cuts = set(packet[1:-1] + interface[1:-1])
    for run in runs:
        if run in (packet, interface):
            continue
        source = tree[run[0]][1]
        while source.startswith("clkbuf_"):
            source = tree[source][1]
        cuts.update(run[3:8] if source == packet[-1] else run[1:8])
    # Retain two intermediate stages on the input tree. Further advance
    # would consume hold margin on the lane 1 receive register.
    cuts.update(chains["PIN"][i] for i in (2, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 16))
    cuts.update(chains["core_gate"][i] for i in (2, 4, 6, 9, 12, 15, 18, 21))
    return cuts, {packet[0], interface[0], tree["core_gate"][1]}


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
    # Revision 6 samples the wait grant on the last active core edge,
    # even when no interface updates are needed.
    expected_chains = set(BYPASS_STAGES)
    if "interface_gate" in tree and not any(q == "waiting" for _, _, q in tree.values()):
        expected_chains.remove("core_gate")
    if chains.keys() != expected_chains:
        raise ValueError("Missing register clock chain")
    bypass = {chain[stage-1] for root, chain in chains.items()
              for stage in BYPASS_STAGES[root]}
    compact = False
    keep_drive = set()
    if "interface_gate" in tree:
        # The earlier compact clock plan is tied to its exact CTS clusters.
        # Recompute leaf sizes and keep the shared trunks on SNI designs.
        if "core_gate" in chains:
            cuts, keep_drive = wait_cuts(tree, children, chains)
            bypass.update(cuts)
        elif not any(q and q.endswith(".stream.sni_data") for _, _, q in tree.values()):
            core, sync, compact = shared_cuts(tree, children)
            if len(chains["PIN"]) <= max(sync) + 1:
                raise ValueError("Short synchronizer balancing chain")
            bypass.update(chains["PIN"][index] for index in sync)
            bypass.update(core)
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
        if compact and source == "core_gate":
            if (parent == "core_gate" or COMPACT_TAPS.intersection(loads) or
                    (name.startswith("delaybuf_") and any(n.startswith("clkbuf_") for n in loads)) or
                    (name.startswith("clkbuf_") and all(n.startswith("clkbuf_") for n in loads))):
                small.add(name)
        # The two context trees switch on almost every active cycle.
        # Keep the packet launch branches and primary driver at full drive.
        if compact and (source in ("lane0.context_gate", "lane1.context_gate") or
                        (source == "core_gate" and name.startswith("clkbuf_") and
                         parent.startswith("delaybuf_") and
                         not any(g.endswith(".packet_gate") for g in loads))):
            small.add(name)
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
        if (compact and parent.startswith("clkbuf_") and source not in ("PIN", "core_gate")
                and all(n.startswith("clkbuf_") for n in loads)):
            small.add(name)
        # The always-on and older shared register trees have low fanout.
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
    # Keep x2 drive at a new terminal after bypassing a bank clock stage.
    for name in bypass:
        if any(n.endswith("_gate") for n in children[name]):
            small.discard(tree[name][1])
    small -= bypass | keep_drive
    return sorted(bypass), sorted(small)


def write_actions(directory, small, bypass=(), moves=(), leaves=()):
    """Emit every list, including empty ones, on each pass through trim_clocks.tcl."""
    directory = Path(directory)
    (directory / "drive.txt").write_text("")
    (directory / "launch_taps.txt").write_text("")
    with (directory / "connect.txt").open("w") as out:
        for row in moves:
            print(*row, file=out)
    for filename, names in (("bypass.txt", bypass), ("leaves.txt", leaves), ("resize.txt", small)):
        (directory / filename).write_text("".join(name + "\n" for name in names))


def launch_taps(tree):
    """Choose taps from the packet clock tree for falling-edge SNI flops.

    With both the FIFO interface and SNI, use each packet gate directly.
    Keep the original lane 1 plan for the older SNI-only layout.
    """
    taps = {}
    if "interface_gate" in tree:
        if not any(q and q.endswith((".stream.sni_data", ".stream.sni_enable"))
                   for _, _, q in tree.values()):
            return taps
        for lane in ("lane0", "lane1"):
            for signal in ("sni_data", "sni_enable"):
                q = f"{lane}.stream.{signal}"
                inv, = (p for _, p, net in tree.values() if net == q)
                kind, parent, _ = tree[inv]
                if not kind.startswith("inv_"):
                    raise ValueError(f"Missing SNI launch inverter for {q}")
                seen = set()
                while parent != "PIN" and tree[parent][0].startswith("buf_"):
                    if parent in seen:
                        raise ValueError(f"Clock cycle at {parent}")
                    seen.add(parent)
                    parent = tree[parent][1]
                if parent != f"{lane}.packet_gate":
                    raise ValueError(f"Unexpected SNI launch clock for {q}")
                taps[inv] = parent
        return taps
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
    drives = wait_drives(tree)
    write_actions(directory, [n for n in small if n not in drives], bypass=bypass)
    if drives:
        with (Path(directory) / "drive.txt").open("w") as stream:
            for name, size in drives.items():
                if size != 2:
                    print(name, "CLOCK", 2, size, file=stream)
            for name, size in WAIT_DATA.items():
                print(name, "SIGNAL", 1, size, file=stream)
    (Path(directory) / "launch_taps.txt").write_text("".join(
        f"{inv} {src}\n" for inv, src in sorted(launch_taps(tree).items())))


def verify(before, after, *, launch_eco=False):
    """Require exactly the planned substitutions and bypasses."""
    bypass, small = plan(before)
    expected = before.copy()
    for inv, source in launch_taps(before).items():
        expected[inv] = (before[inv][0], source, None)
    for name in bypass:
        del expected[name]
    for name, (cell, driver, q) in expected.items():
        while driver in bypass:
            driver = before[driver][1]
        expected[name] = ("buf_1" if name in small else cell, driver, q)
    for name, size in wait_drives(before).items():
        _, driver, q = expected[name]
        expected[name] = (f"buf_{size}", driver, q)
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
