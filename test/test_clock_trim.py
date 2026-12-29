# SPDX-License-Identifier: Apache-2.0
"""Exercise the clock ECO without needing a PDK or an OpenROAD checkpoint."""
import pytest

from scripts.clock_trim import plan, read_tree, verify, write_actions
from scripts.clock_groups import regroup, verify_regroup
from scripts.active_clock import compact, delay, verify_compact, verify_connectivity, write_compact


def wait_tree():
    tree = {"core_gate": ("lgcp_1", "PIN", None)}

    def branch(*stages, parent="core_gate"):
        for name, drive in stages:
            tree[name] = (f"buf_{drive}", parent, None)
            parent = name
        return parent

    source = branch(("clkbuf_source", 4))
    w = branch(*[(delay(i), 2) for i in range(99, 120)])
    tree["ff"] = ("dfrbpq_1", w, "waiting")
    for name, drive in (("clkbuf_1_0_0_core_clk", 4), ("clkbuf_regs_2_clk", 2),
                        ("clkbuf_regs_3_clk", 2), ("clkbuf_leaf_4_core_clk", 8)):
        branch((name, drive), parent=source)
    branch((delay(90), 2), (delay(98), 2), ("clkbuf_1_1_0_core_clk", 2), parent=source)
    branch(("clkbuf_1_1_1_core_clk", 8), ("clkbuf_leaf_3_core_clk", 4), parent=source)
    branch(("clkbuf_1_0_1_core_clk", 4), (delay(86), 8), (delay(89), 8), (delay(77), 1))
    for i in (145, 144, 143, 142, 37, 30, 29, 5, 4, 11, 14, 26, 25, 24,
              22, 18, 44, 43, 51, 50, 49, 61, 59, 56, 54):
        branch((delay(i), 2), (f"clkbuf_end{i}", 2), parent=source)
    return tree


def wait_netlist(tree):
    lines = []
    for name, (kind, parent, q) in tree.items():
        net = "clk" if parent == "PIN" else parent + "_out"
        if q:
            pins = f".CLK({net}), .Q({q}), .D(data)"
        elif kind == "lgcp_1":
            pins = f".CLK({net}), .GCLK({name}_out), .GATE(enable)"
        else:
            pins = f".A({net}), .X({name}_out)"
        lines.append(f"  sg13cmos5l_{kind} {name} ({pins});")
    return "\n".join(lines)


def test_wait_clock_compaction(tmp_path):
    tree = wait_tree()
    changes, cuts, sizes, result = compact(tree)
    assert result["ff"] == ("dfrbpq_1", "clkbuf_1_1_0_core_clk", "waiting")
    assert len(cuts) == 49 and len(sizes) == 6
    assert result[delay(89)] == ("buf_4", "clkbuf_1_0_1_core_clk", None)
    verify_compact(tree, result)
    with pytest.raises(ValueError, match="Unplanned"):
        verify_compact(tree, {**result, "ff": tree["ff"]})
    before, after = map(wait_netlist, (tree, result))
    verify_connectivity(before, after)
    with pytest.raises(ValueError, match="Unexpected cell or signal"):
        verify_connectivity(before, after.replace(".D(data)", ".D(other)"))
    netlist = tmp_path / "before.v"
    netlist.write_text(before)
    write_compact(netlist, tmp_path)
    commands = (tmp_path / "edits.txt").read_text().splitlines()
    assert len(commands) == len(changes) + len(cuts) + len(sizes)
    assert commands.index("remove delaybuf_119_clk") < commands.index("remove delaybuf_99_clk")


@pytest.mark.parametrize("name,change,reason", [
    ("extra", ("buf_1", delay(99), None), "not private"),
    ("extra", ("buf_1", delay(14), None), "Unexpected clock buffer"),
    ("clkbuf_1_1_0_core_clk", ("buf_2", "PIN", None), "Clock domain changed|Unexpected clock buffer"),
    ("clkbuf_1_1_1_core_clk", ("buf_4", "core_gate", None), "Unexpected clock driver"),
    ("clkbuf_source", ("buf_4", "PIN", None), "Clock domain changed"),
    ("clkbuf_source", ("buf_4", "clkbuf_source", None), "Clock loop"),
])
def test_reject_unsafe_compaction(name, change, reason):
    with pytest.raises(ValueError, match=reason):
        compact({**wait_tree(), name: change})


def compact_tree():
    tree = {f"lane{i}.packet_gate": ("lgcp_1", "PIN", None) for i in range(2)}
    for i in range(4):
        tree[f"parent{i}"] = ("buf_1", "PIN", None)
    for i in range(8):
        tree[f"leaf{i}"] = ("buf_1", f"parent{i//2}", None)
        for j in range(4):
            tree[f"sync{i}_{j}"] = ("dfrbpq_1", f"leaf{i}", f"sync[{4*i+j}]")

    for gate in ("seed", "poly", "residue", "bytes"):
        tree[f"lane1.stream.{gate}_gate"] = ("lgcp_1", "crc" if gate == "seed" else "byte", None)
    tree["crc"] = ("buf_2", "lane1.packet_gate", None)
    tree["byte"] = ("buf_2", "lane1.packet_gate", None)
    tree["lane0.stream.bytes_gate"] = ("lgcp_1", "lane0.packet_gate", None)
    parent = "lane1.packet_gate"
    for i in range(16):
        tree[f"delaybuf_{i}"] = ("buf_2", parent, None)
        parent = f"delaybuf_{i}"
    tree["gate"] = ("lgcp_1", parent, None)
    for i, (lane, fields) in enumerate((
        (0, "state[2] ticks[2] ticks[3]"), (0, "ticks[0]"),
        (1, "ticks[7] ticks[3] ticks[4] ticks[5]"), (1, "ticks[0] level problem[0]"),
        (1, "queued state[2] state[4]"), (1, "state[0]"),
        (0, "literal[8] literal[26]"), (0, "literal[16]"),
    )):
        domain = "lane0.stream.bytes_gate" if i >= 6 else f"lane{lane}.packet_gate"
        tree[f"tap{i}"] = ("buf_1", domain, None)
        for field in fields.split():
            q = f"lane{lane}.stream.{field}"
            tree[q] = ("dfrbpq_1", f"tap{i}", q)
    return tree


def test_local_clock_groups(tmp_path):
    tree = compact_tree()
    moves, cuts, small, final = regroup(tree)
    assert (len(moves), len(cuts), len(small)) == (12, 8, 16)
    assert final["sync1_2"][1] == "parent0"
    assert final["lane1.stream.ticks[4]"][1] == "tap3"
    assert final["lane1.stream.poly_gate"][1] == "crc"
    assert final["lane0.stream.literal[26]"][1] == "tap7"
    assert final["crc"][0] == "buf_2" and "leaf0" not in final
    verify_regroup(tree, final)
    with pytest.raises(ValueError, match="Unplanned"):
        verify_regroup(tree, {**final, "sync1_2": tree["sync1_2"]})
    write_actions(tmp_path, small, leaves=cuts, moves=moves)
    assert (tmp_path / "leaves.txt").read_text().split() == cuts
    write_actions(tmp_path, [])
    assert not (tmp_path / "connect.txt").read_text() and not (tmp_path / "leaves.txt").read_text()


@pytest.mark.parametrize("name,change,reason", [
    ("tap3", ("buf_1", "lane0.packet_gate", None), "packet clock"),
    ("tap7", ("buf_1", "lane0.packet_gate", None), "packet clock"),
    ("tap2", ("buf_1", "tap2", None), "Clock loop"),
    ("extra", ("inv_1", "leaf3", None), "synchronizer"),
    ("extra", ("buf_2", "delaybuf_6", None), "balancing"),
])
def test_reject_changed_clock_topology(name, change, reason):
    with pytest.raises(ValueError, match=reason):
        regroup({**compact_tree(), name: change})


def example():
    tree = {"clkbuf_root": ("buf_8", "PIN", None),
            "core_gate": ("lgcp_1", "clkbuf_root", None)}
    for lane in range(2):
        tree[f"lane{lane}.packet_gate"] = ("lgcp_1", "core_gate", None)
    for index, source in enumerate(("PIN", "core_gate", "lane0.packet_gate", "lane1.packet_gate")):
        parent = source
        for i in range(12 if index < 2 else 8):
            name = f"delaybuf_{index}_{i}"
            tree[name] = ("buf_2", parent, None)
            parent = name
        tree[f"clkbuf_regs_{index}"] = ("buf_2", parent, None)
    for domain in ("context", "watchdog", "timing", "stream.report"):
        gate = f"lane0.{domain}_gate"
        leaf = f"clkbuf_{domain}"
        tree[gate] = ("lgcp_1", "clkbuf_root", None)
        tree[leaf] = ("buf_2", gate, None)
        tree[f"reg_{domain}"] = ("dfrbpq_1", leaf, domain)
    tree["clkbuf_packet"] = ("buf_2", "lane0.packet_gate", None)
    for i in range(6):
        tree[f"control{i}"] = ("dfrbpq_1", "clkbuf_packet", f"control[{i}]")
    return tree


def test_wait_register_balancing():
    tree = example()
    tree["interface_gate"] = ("lgcp_1", "core_gate", None)
    tree["grant"] = ("dfrbpq_1", "clkbuf_regs_1", "waiting")
    tree["clkbuf_spine"] = ("buf_2", "core_gate", None)
    parent = "clkbuf_spine"
    for j in range(4):
        name = f"delaybuf_packet_{j}"
        tree[name] = ("buf_2", parent, None)
        parent = name
    tree["clkbuf_packet_tap"] = ("buf_2", parent, None)
    tree["lane0.packet_gate"] = ("lgcp_1", "clkbuf_packet_tap", None)
    for index, count in enumerate((22, 26)):
        for i in range(12, count):
            tree[f"delaybuf_{index}_{i}"] = ("buf_2", f"delaybuf_{index}_{i-1}", None)
        tree[f"clkbuf_regs_{index}"] = ("buf_2", f"delaybuf_{index}_{count-1}", None)
    for i, count in enumerate((9, 9, 13, 13)):
        parent = f"clkbuf_branch{i}"
        tree[parent] = ("buf_2", "delaybuf_packet_3" if i in (1, 2) else "core_gate", None)
        for j in range(count):
            name = f"delaybuf_branch{i}_{j}"
            tree[name] = ("buf_2", parent, None)
            parent = name
        tree[f"gate{i}"] = ("lgcp_1", parent, None)
    tree["interface_gate"] = ("lgcp_1", "delaybuf_branch3_12", None)
    cuts, small = plan(tree)
    assert len(cuts) == 52 and not set(cuts).intersection(small)
    assert {"delaybuf_packet_1", "delaybuf_packet_2"} <= set(cuts)
    assert {name for name in cuts if name.startswith("delaybuf_branch")} == {
        f"delaybuf_branch{i}_{j}" for i, indices in enumerate(
            (range(1, 8), range(3, 8), range(3, 8), range(1, 12))) for j in indices}
    tree["stray"] = ("lgcp_1", "delaybuf_branch0_3", None)
    with pytest.raises(ValueError, match="balancing branches"):
        plan(tree)


def test_selection_and_bypass():
    tree = example()
    cuts, small = plan(tree)
    assert cuts == [f"delaybuf_{n}_{i}" for n in range(4) for i in ((4, 9) if n == 1 else (4,))]
    assert set(small) == {
        f"delaybuf_{n}_{i}" for n in range(4) for i in range(1, 11 if n < 2 else 7)
        if i != 4 and (n != 1 or i != 9)
    } | {"clkbuf_context", "clkbuf_watchdog", "clkbuf_timing", "clkbuf_stream.report",
         "clkbuf_packet"}
    after = tree.copy()
    for name in cuts:
        prefix, index = name.rsplit("_", 1)
        del after[name]
        after[f"{prefix}_{int(index)+1}"] = ("buf_2", f"{prefix}_{int(index)-1}", None)
    for name in small:
        after[name] = ("buf_1", after[name][1], None)
    assert verify(tree, after)["buf_1"] == len(small)
    for name, change in (
        ("clkbuf_root", ("buf_2", "PIN", None)),
        ("delaybuf_2_0", ("buf_1", "lane0.packet_gate", None)),
        ("reg_context", ("dfrbpq_1", "clkbuf_watchdog", "context")),
        ("delaybuf_0_5", ("buf_1", "delaybuf_0_2", None)),
    ):
        with pytest.raises(ValueError, match="Unplanned"):
            verify(tree, {**after, name: change})


def test_large_leaf_and_branched_delay():
    tree = example()
    for i in range(6):
        tree[f"clkload{i}"] = ("inv_1", "clkbuf_context", None)
    tree["clkload6"] = ("inv_1", "clkbuf_packet", None)
    assert {"clkbuf_context", "clkbuf_packet"} <= set(plan(tree)[1])
    tree["clkload7"] = ("inv_1", "clkbuf_context", None)
    tree["clkload8"] = ("inv_1", "clkbuf_packet", None)
    small = plan(tree)[1]
    assert "clkbuf_context" not in small
    assert "clkbuf_packet" not in small
    tree["extra"] = ("dfrbpq_1", "delaybuf_0_4", "extra")
    with pytest.raises(ValueError, match="serial"):
        plan(tree)


def test_missing_packet_chain():
    tree = example()
    del tree["clkbuf_regs_2"]
    with pytest.raises(ValueError, match="Missing register"):
        plan(tree)


def test_gated_interface_tree():
    from scripts.check_clocks import check_interface_clocks
    tree = example()
    tree["interface_gate"] = ("lgcp_1", "core_gate", None)
    with pytest.raises(ValueError, match="register clock chain"):
        plan(tree)
    del tree["clkbuf_regs_1"]
    for i in range(12):
        del tree[f"delaybuf_1_{i}"]
    tree["delaybuf_0_12"] = ("buf_2", "delaybuf_0_11", None)
    tree["delaybuf_0_13"] = ("buf_2", "delaybuf_0_12", None)
    tree["clkbuf_regs_0"] = ("buf_2", "delaybuf_0_13", None)
    for index in range(4):
        parent = f"clkbuf_branch{index}"
        tree[parent] = ("buf_2", "core_gate", None)
        for stage in range(6):
            name = f"delaybuf_shared{index}_{stage}"
            tree[name] = ("buf_2", parent, None)
            parent = name
        tree[f"gate{index}"] = ("lgcp_1", parent, None)
    tree["clkbuf_spine"] = ("buf_2", "delaybuf_shared1_5", None)
    tree["delaybuf_s0"] = ("buf_2", "clkbuf_spine", None)
    tree["delaybuf_s1"] = ("buf_2", "delaybuf_s0", None)
    tree["delaybuf_s2"] = ("buf_2", "delaybuf_s1", None)
    tree["lane1.timing_gate"] = ("lgcp_1", "delaybuf_s2", None)
    cuts, small = plan(tree)
    assert set(cuts) == {"delaybuf_0_4", "delaybuf_0_9", "delaybuf_0_12",
                         "delaybuf_2_4", "delaybuf_3_4", "delaybuf_s1"} | {
        f"delaybuf_shared{i}_{j}" for i in range(4) for j in (2, 4)}
    assert set(cuts).isdisjoint(small)
    assert "delaybuf_0_13" in small and "delaybuf_0_0" not in small
    for index in range(4):
        assert f"delaybuf_shared{index}_0" in small
        assert f"delaybuf_shared{index}_5" not in small
    with pytest.raises(ValueError, match="timing spine"):
        plan({**tree, "tap": ("lgcp_1", "delaybuf_s1", None)})
    with pytest.raises(ValueError, match="matched core"):
        plan({**tree, "tap": ("lgcp_1", "delaybuf_shared0_1", None)})
    parents = {"interface_gate": "core_gate", "core_gate": ""}
    flops = {f"{p}_{s}[{i}]": "" for p in ("pin", "host")
             for s in ("meta", "sync") for i in range(8)}
    flops.update({f"lane{n}.capture.prev[{i}]": "interface_gate"
                  for n in range(2) for i in range(4)})
    flops.update({q: "interface_gate" for q in ("selected", *(f"net{i}" for i in range(8)))})
    flops["waiting"] = "core_gate"
    flops.update({f"wake{lane}[{i}]": "interface_gate" for lane in range(2) for i in range(4)})
    check_interface_clocks(flops, parents)
    with pytest.raises(ValueError, match="parent"):
        check_interface_clocks(flops, dict(parents, interface_gate=""))
    for q, gate in (("pin_sync[0]", "interface_gate"), ("selected", "core_gate"),
                    ("lane1.capture.prev[2]", "lane1.exec_gate"),
                    ("waiting", "interface_gate"), ("wake1[2]", "lane1.exec_gate")):
        with pytest.raises(ValueError):
            check_interface_clocks({**flops, q: gate}, parents)


def test_compact_shared_branches():
    tree = {k: v for k, v in example().items()
            if not k.startswith(("delaybuf_1_", "clkbuf_regs_1"))}

    def run(name, parent, count, gate):
        for index in range(count):
            driver = f"delaybuf_{name}_{index}"
            tree[driver] = ("buf_2", parent, None)
            parent = driver
        tree[gate] = ("lgcp_1", parent, None)
        return parent

    for i in range(12, 21):
        tree[f"delaybuf_0_{i}"] = ("buf_2", f"delaybuf_0_{i-1}", None)
    tree["clkbuf_regs_0"] = ("buf_2", "delaybuf_0_20", None)
    tree["clkbuf_shared"] = ("buf_2", "core_gate", None)
    run("left", "clkbuf_shared", 10, "lane0.context_gate")
    run("right", "clkbuf_shared", 10, "lane1.exec_gate")
    run("timing", "clkbuf_shared", 3, "lane0.timing_gate")
    tree["delaybuf_upper_0"] = ("buf_2", "clkbuf_shared", None)
    tree["delaybuf_upper_1"] = ("buf_2", "delaybuf_upper_0", None)
    tree["clkbuf_upper"] = ("buf_2", "delaybuf_upper_1", None)
    tree["lane1.context_gate"] = ("lgcp_1", "clkbuf_upper", None)
    for side in ("hi", "lo"):
        tap = run(f"tap_{side}", "clkbuf_shared", 1, f"gate_{side}")
        run(side, tap, 2, f"lane1.sram_{side}_gate")
    packet = run("packet", "clkbuf_shared", 3, "lane0.packet_gate")
    fifo = run("fifo", packet, 8, "lane0.txq.store_gate")
    run("tail", fifo, 1, "interface_gate")
    tap = run("tap", "clkbuf_shared", 1, "lane0.rxq.store_gate")
    run("memory", tap, 3, "lane0.sram_lo_gate")
    cuts, small = plan(tree)
    assert set(cuts) == {
        f"delaybuf_{branch}_{i}" for branch in ("left", "right") for i in range(1, 9)
    } | {f"delaybuf_fifo_{i}" for i in range(1, 7)} | {
        "delaybuf_packet_1", "delaybuf_upper_1", "delaybuf_memory_1", "delaybuf_timing_1",
        "delaybuf_hi_1", "delaybuf_lo_1",
        "delaybuf_2_4", "delaybuf_3_4",
    } | {f"delaybuf_0_{i}" for i in (2, 4, 6, 8, 10, 12, 14, 16, 18, 19)}
    assert {packet, fifo, tap, "delaybuf_hi_0", "delaybuf_lo_0"}.isdisjoint(cuts)
    assert {packet, "delaybuf_hi_0", "delaybuf_lo_0"}.isdisjoint(small)
    assert {"clkbuf_upper", "clkbuf_shared", fifo, tap} <= set(small)
    for stage in ("delaybuf_fifo_1", "delaybuf_left_2", "delaybuf_memory_0", "delaybuf_hi_0"):
        with pytest.raises(ValueError, match="matched core"):
            plan({**tree, "other_gate": ("lgcp_1", stage, None)})


def test_parse_clock_nets():
    tree = read_tree(r"""
 sg13cmos5l_buf_8 clkbuf_root (.A(clk), .X(main));
 sg13cmos5l_lgcp_1 \lane0.context_gate  (.GATE(en), .CLK(main), .GCLK(branch));
 sg13cmos5l_buf_2 \clkbuf_2_leaf  (.A(branch), .X(leaf));
 sg13cmos5l_dfrbpq_1 _120_ (.D(data), .CLK(leaf), .Q(\lane0.capture.measuring ));
 sg13cmos5l_inv_1 clkload0 (.A(leaf));
 RM_IHPSG13_1P_256x64_c2_bm_bist \lane0.sram  (.A_CLK(main), .A_REN(en));
""")
    assert tree["_120_"] == ("dfrbpq_1", "clkbuf_2_leaf", "lane0.capture.measuring")
    assert tree["clkbuf_2_leaf"][1] == "lane0.context_gate"
    assert tree["clkload0"][1] == "clkbuf_2_leaf"
    assert tree["lane0.sram"][1] == "clkbuf_root"


def test_sni_launch_clocks():
    from scripts.check_clocks import clock_sources
    netlist = r"""
 sg13cmos5l_lgcp_1 \lane0.packet_gate  (.CLK(clk), .GCLK(pkt));
 sg13cmos5l_buf_2 clkbuf_leaf (.A(pkt), .X(leaf));
 sg13cmos5l_inv_1 inv_clk (.A(leaf), .Y(neg));
 sg13cmos5l_inv_1 inv_data (.A(data), .Y(other));
 sg13cmos5l_dfrbpq_1 tx (.CLK(neg), .D(data), .Q(\lane0.stream.sni_data ));
 sg13cmos5l_dfrbpq_1 en (.CLK(neg), .D(other), .Q(\lane0.stream.sni_enable ));
 sg13cmos5l_dfrbpq_1 rx (.CLK(leaf), .D(d), .Q(\lane0.stream.level ));
"""
    tree = read_tree(netlist)
    assert tree["inv_clk"] == ("inv_1", "clkbuf_leaf", None)
    assert tree["tx"][1] == tree["en"][1] == "inv_clk"
    assert "inv_data" not in tree
    flops, _ = clock_sources(netlist)
    assert len(flops) == 3 and set(flops.values()) == {"lane0.packet_gate"}
    for a, b in ((".CLK(neg)", ".CLK(leaf)"), (".CLK(leaf)", ".CLK(neg)")):
        with pytest.raises(ValueError, match="Wrong clock edge"):
            clock_sources(netlist.replace(a, b, 1))


@pytest.mark.parametrize("routed", [False, True])
def test_launch_taps(tmp_path, routed):
    from scripts.clock_trim import launch_taps, write_plan
    from scripts.select_holds import preview_trim

    netlist = tmp_path / "clock.v"
    cells = [" sg13cmos5l_buf_8 clkbuf_main (.A(clk), .X(main));",
             " sg13cmos5l_lgcp_1 core_gate (.CLK(main), .GCLK(core));"]
    for i in range(2):
        cells.append(f" sg13cmos5l_lgcp_1 lane{i}.packet_gate (.CLK(core), .GCLK(pkt{i}));")
    if routed:
        cells.append(" sg13cmos5l_lgcp_1 interface_gate (.CLK(core), .GCLK(iface));")
    for i, net in enumerate(("clk", "iface" if routed else "core", "pkt0", "pkt1")):
        for j in range(12):
            cells.append(f" sg13cmos5l_buf_2 delaybuf_{i}_{j} (.A({net}), .X(d{i}_{j}));")
            net = f"d{i}_{j}"
        cells.append(f" sg13cmos5l_buf_2 clkbuf_regs_{i} (.A({net}), .X(tree{i}));")
    for i in range(2):
        cells.extend([
            f" sg13cmos5l_buf_2 clkbuf_leaf{i} (.A(tree{i+2}), .X(pos{i}));",
            f" sg13cmos5l_inv_1 inv{i} (.A(pos{i}), .Y(neg{i}));",
            f" sg13cmos5l_dfrbpq_1 ff{i} (.CLK(neg{i}), .Q(lane{i}.stream.sni_data));",
            f" sg13cmos5l_dfrbpq_1 rx{i} (.CLK(pos{i}), .Q(lane{i}.stream.level));",
        ])
        if routed:
            cells.append(f" sg13cmos5l_dfrbpq_1 en{i} (.CLK(neg{i}), .Q(lane{i}.stream.sni_enable));")
    netlist.write_text("\n".join(cells))
    tree = read_tree(netlist.read_text())
    taps = {"inv0": "lane0.packet_gate", "inv1": "lane1.packet_gate"} if routed else {"inv1": "clkbuf_regs_3"}
    assert launch_taps(tree) == taps
    if routed:
        with pytest.raises(ValueError, match="Unexpected SNI launch"):
            launch_taps({**tree, "inv1": ("inv_1", "lane0.packet_gate", None)})
    write_plan(netlist, tmp_path)
    assert (tmp_path / "launch_taps.txt").read_text() == "".join(f"{k} {v}\n" for k, v in taps.items())
    preview = tmp_path / "preview.v"
    bypass = preview_trim(netlist, preview)
    after = read_tree(preview.read_text())
    for name in bypass:
        for n, (cell, parent, q) in list(after.items()):
            if parent == name:
                after[n] = cell, tree[name][1], q
        del after[name]
    assert verify(tree, after)
    after["inv1"] = tree["inv1"]
    with pytest.raises(ValueError, match="Unplanned"):
        verify(tree, after)


def test_early_packet_gate_launch():
    tree = example()
    for name in ("clkbuf_leaf_1_core_clk", "clkbuf_1_1_1_core_clk"):
        tree[name] = ("buf_2", "core_gate", None)
    for lane in range(2):
        for signal in ("sni_data", "sni_enable"):
            name = f"lane{lane}.stream.{signal}"
            tree[name + "_inv"] = ("inv_1", f"clkbuf_regs_{lane + 2}", None)
            tree[name + "_ff"] = ("dfrbpq_1", name + "_inv", name)
    cuts, small = plan(tree)
    after = {}
    for name, (cell, parent, q) in tree.items():
        if name in cuts:
            continue
        if parent in cuts:
            parent = tree[parent][1]
        if name in small:
            cell = "buf_1"
        if name.endswith("_core_clk"):
            cell = "buf_4"
        if name.endswith("_inv"):
            parent = name.split(".")[0] + ".packet_gate"
        after[name] = cell, parent, q
    assert verify(tree, after, launch_eco=True)["buf_4"] == 2
    for name in ("lane0.stream.sni_enable_inv", "lane1.stream.sni_data_inv",
                 "clkbuf_leaf_1_core_clk"):
        with pytest.raises(ValueError, match="Unplanned"):
            verify(tree, {**after, name: tree[name]}, launch_eco=True)


def test_local_cancel_logic():
    from itertools import product
    from scripts.sni_launch import evaluate, parse

    cells, drivers = parse("""
 sg13cmos5l_nor3_2 watch (.A(a), .B(b), .C(c), .Y(allowed));
 sg13cmos5l_nor2b_2 keep (.A(d), .B_N(allowed), .Y(running));
 sg13cmos5l_and2_2 drive (.A(running), .B(e), .X(valid));
""")
    for a, b, c, d, e in product((0, 1), repeat=5):
        values = dict(zip("abcde", (a, b, c, d, e)))
        assert evaluate("valid", values, cells, drivers) == (e and not (a or b or c or d))


def test_split_memory_ownership():
    from scripts.check_clocks import check_sram_clocks
    tree = example()
    for lane in range(2):
        for side in ("lo", "hi"):
            name = f"lane{lane}.sram_{side}"
            tree[name + "_gate"] = ("lgcp_1", "core_gate", None)
            tree[name] = ("1P_256x32_c2_bm_bist", name + "_gate", None)
    check_sram_clocks(tree)
    for instance, change in (
        ("lane0.sram_lo", tree["lane0.sram_hi"]),
        ("lane0.sram_hi_gate", ("lgcp_1", "clkbuf_root", None)),
        ("lane1.sram_lo", ("1P_256x64_c2_bm_bist", "lane1.sram_lo_gate", None)),
        ("other", ("dfrbpq_1", "lane1.sram_hi_gate", "alias")),
    ):
        with pytest.raises(ValueError, match="SRAM clock"):
            check_sram_clocks({**tree, instance: change})
