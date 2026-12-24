# SPDX-License-Identifier: Apache-2.0
"""Exercise the clock ECO without needing a PDK or an OpenROAD checkpoint."""
import pytest

from scripts.clock_trim import plan, read_tree, verify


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
    check_interface_clocks(flops, parents)
    with pytest.raises(ValueError, match="parent"):
        check_interface_clocks(flops, dict(parents, interface_gate=""))
    for q, gate in (("pin_sync[0]", "interface_gate"), ("selected", "core_gate"),
                    ("lane1.capture.prev[2]", "lane1.exec_gate")):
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
