# SPDX-License-Identifier: Apache-2.0
"""Regression checks for physical selection and clock preservation."""
import pytest

from scripts import balance_hold, fast_hold, margin_hold
from scripts.check_clocks import HOLD_FLOORS, SETUP_FLOORS, check_path_margins, fifo_paths
from scripts.check_clocks import (check_bank_clocks, check_packet_clocks, check_removed_pins,
                                  check_packet_banks, clock_sources, fifo_banks, packet_registers)
from scripts.hold_eco import check_clock_edits, check_selection, clock_route, write_patches
from scripts.hold_eco import check_padding, check_setup_drivers
from scripts.hold_recovery import LOCKED, RESIZE, SITES, verify_recovery, write_locks, write_recovery
from scripts.select_holds import output_drivers, setup_drivers
from scripts.hold_eco import check_margin
from scripts.hold_margin import candidates, endpoints
from scripts.select_holds import CELL, clears_guard, destinations, local_holds, one_per_destination, probe
from scripts.tie_groups import check_groups, check_spacers, clusters, freed_sites, write_groups


def test_extracted_margin_coverage():
    netlist = {"first": ("dfrbpq_1", {}), "second": ("dfrbpq_2", {}),
               "logic": ("nand4_1", {}), "enable": ("lgcp_1", {})}
    report = ("DATA logic/D 0.120\nDATA first/D 0.200\nDATA second/D 0.199999\n"
              "Startpoint: first\nEndpoint: enable (rising clock gating-check end-point)\n"
              "Path Type: min\n  0.191 slack (MET)\n")
    assert margin_hold.select_sinks(netlist, report) == [("second", "D"), ("enable", "GATE")]
    for broken in (report.replace("first/D", "second/D"), report.split("Startpoint:")[0],
                   report.replace("0.200", "inf"), report.replace("min", "max")):
        with pytest.raises(ValueError):
            margin_hold.select_sinks(netlist, broken)


def test_margin_before_existing_guards():
    cells = {"src": ("buf_1", {"X": "a"}),
             "hold_guard_0": ("dlygate4sd3_1", {"A": "a", "X": "b"}),
             "hold_guard_1": ("dlygate4sd1_1", {"A": "b", "X": "c"}),
             "ff": ("dfrbpq_1", {"D": "c"})}
    assert margin_hold.private_targets(cells, [("ff", "D")]) == [("hold_guard_0", "A")]
    cells["neighbor"] = ("dfrbpq_1", {"D": "a"})
    assert margin_hold.private_targets(cells, [("ff", "D"), ("neighbor", "D")]) == [
        ("hold_guard_0", "A"), ("neighbor", "D")]
    cells["tap"] = ("a22oi_1", {"B1": "a"})
    assert margin_hold.private_targets(cells, [("ff", "D")]) == [("hold_guard_0", "A")]
    cells["tap"] = ("buf_1", {"A": "a"})
    with pytest.raises(ValueError, match="private branch"):
        margin_hold.private_targets(cells, [("ff", "D")])


def test_margin_netlist_audit():
    source = (" sg13cmos5l_buf_1 src (.A(in), .X(a));\n"
              " sg13cmos5l_dfrbpq_1 ff (.D(a), .Q(q));\n"
              " sg13cmos5l_lgcp_1 gate (.GATE(q), .CLK(clk), .GCLK(gclk));\n")
    def report(view, stages=1):
        # Exercise one and two stages independently of the chosen reserves.
        data, enable, delay = margin_hold.RESERVE[view]
        return (f"DATA ff/D {data - (stages - .5) * delay:.6f}\nStartpoint: ff\n"
                "Endpoint: gate (rising clock gating-check end-point)\n"
                f"Path Type: min\n  {enable - .5 * delay:.6f} slack (MET)\n")
    result = (source.replace(".D(a)", ".D(b)").replace(".GATE(q)", ".GATE(e)") +
              " sg13cmos5l_buf_1 marginbuf_eco_1 (.A(a), .X(b));\n"
              " sg13cmos5l_buf_1 marginbuf_eco_2 (.A(q), .X(e));\n")
    views = {v: report(v) for v in margin_hold.RESERVE}
    mode = "".join(f" sg13cmos5l_buf_1 {name} (.A({net}), .X(net{name[6:]}));\n"
                   for name, (net, _) in margin_hold.PAD_DRIVERS.items())
    source += mode
    result += mode.replace("buf_1", "buf_2")
    margin_hold.verify_margin(source, result, views)
    with pytest.raises(ValueError):
        margin_hold.verify_margin(source, result.replace("buf_2 fanout1195", "buf_1 fanout1195"), views)
    with pytest.raises(ValueError, match="Unexpected output driver"):
        margin_hold.verify_margin(source.replace("net1193", "net1191"), result, views)
    for damaged in (result.replace(".A(q)", ".A(a)"), result.replace(".D(b)", ".D(a)"),
                    result.replace(".CLK(clk)", ".CLK(b)")):
        with pytest.raises(ValueError):
            margin_hold.verify_margin(source, damaged, views)
    with pytest.raises(ValueError, match="Missing extracted"):
        margin_hold.verify_margin(source, result, {"fast": report("fast")})

    # Require two private stages on the input, even though just one was
    # indicated at fast. Cross-check their connectivity and exact count.
    views["slow"] = report("slow", 2)
    chain = (result.replace(".D(b)", ".D(c)") +
             " sg13cmos5l_buf_1 marginbuf_eco_3 (.A(b), .X(c));\n")
    margin_hold.verify_margin(source, chain, views)
    for damaged in (result, chain.replace(".A(a)", ".A(q)"), chain.replace(".A(b)", ".A(c)")):
        with pytest.raises(ValueError):
            margin_hold.verify_margin(source, damaged, views)


def test_upgraded_output_avoids_symbol_clock():
    layout = "".join(
        f"    - {name} sg13cmos5l_buf_2 + PLACED ( {4800 * i} 0 ) N ;\n"
        for i, name in enumerate(sorted(margin_hold.PAD_DRIVERS.keys() - {"fanout1419"})))
    layout += ("    - fanout1419 sg13cmos5l_buf_2 + PLACED ( 488160 593460 ) FN ;\n"
               "NETS 1 ;\n    - symbol_clk + USE CLOCK\n"
               "      + FIXED Metal2 ( 490080 577920 ) ( * 602700 ) ;\nEND NETS\n")
    margin_hold.check_pad_tracks(layout)
    with pytest.raises(ValueError, match="fanout1419/A conflicts with clock track at x=490080"):
        margin_hold.check_pad_tracks(layout.replace("FN ;", "N ;"))
    with pytest.raises(ValueError, match="fanout1419/X conflicts"):
        margin_hold.check_pad_tracks(layout.replace("490080", "489600"))
    with pytest.raises(ValueError, match="Missing placed"):
        margin_hold.check_pad_tracks(layout.replace("fanout1419", "wrong"))


def test_margin_sites_avoid_clock_tracks():
    layout = ("UNITS DISTANCE MICRONS 1000 ;\n"
              "ROW r CoreSite 0 0 N DO 11 BY 1 STEP 480 0 ;\n"
              "    - target sg13cmos5l_buf_1 + PLACED ( 0 0 ) N ;\n"
              "NETS 1 ;\n    - clk + USE CLOCK + FIXED Metal2 ( 2400 420 ) ( * 3360 ) ;\n"
              "END NETS\n")
    lef = "MACRO sg13cmos5l_buf_1\n  SIZE 1.92 BY 3.78 ;\n"
    assert list(margin_hold.placement(layout, lef, [("target", "A")])) == [
        ("target", "A", 2400, 0, "N")]
    with pytest.raises(ValueError, match="No clear"):
        list(margin_hold.placement(layout, lef, [("target", "A")] * 2))


def test_single_load_sram_bypass():
    cells = {}
    for index, (parent, gate) in balance_hold.BYPASS.items():
        branch = f"delaynet_{index}_clk"
        cells[f"delaybuf_{index}_clk"] = ("buf_2", {"A": f"delaynet_{parent}_clk", "X": branch})
        cells[gate] = ("lgcp_1", {"CLK": branch, "GATE": "en"})
    with pytest.raises(ValueError, match="SRAM clock branch"):
        balance_hold.bypass_sram_delays({**cells, "tap": ("buf_1", {"A": "delaynet_0_clk"})})
    balance_hold.bypass_sram_delays(cells)
    assert cells == {gate: ("lgcp_1", {"CLK": f"delaynet_{parent}_clk", "GATE": "en"})
                     for parent, gate in balance_hold.BYPASS.values()}


def test_clock_edits_require_exact_exceptions():
    net = "( gate CLK ) + USE CLOCK + FIXED Metal2 ( 0 0 ) ( * 420 )"
    moved = net.replace("420", "840")
    before = {"stable": net, "tap": net, "removed": net}
    after = {"stable": net, "tap": moved}
    assert check_clock_edits(before, after, {"tap"}, {"removed"}) == 1
    with pytest.raises(ValueError, match="protected clock"):
        check_clock_edits(before, after, (), {"removed"})
    with pytest.raises(ValueError, match="net set"):
        check_clock_edits(before, after, {"tap"})


def test_fast_hold_clock_exceptions(tmp_path):
    layout = tmp_path / "clock.def"
    free = "clknet_2_0_0_clk_regs"
    setup = "clknet_1_1_0_lane1.stream.setup_clk"
    body = "".join(f"    - {n} + USE CLOCK + ROUTED Metal2 ( 0 0 ) ;\n"
                   for n in (free, setup, "keep"))
    layout.write_text("\nNETS 3 ;\n" + body + "END NETS\n")
    fast_hold.freeze_clocks(layout, tmp_path)
    assert (tmp_path / "locked.txt").read_text() == setup + " {}\nkeep {}\n"
    layout.write_text(layout.read_text().replace(free, "missing"))
    with pytest.raises(ValueError, match="clock route"):
        fast_hold.freeze_clocks(layout, tmp_path)


def test_private_fast_hold_repairs(tmp_path):
    rows = []
    for name, (master, _) in fast_hold.DRIVERS.items():
        rows.append(f" sg13cmos5l_{master} {name} (.A(src), .X(out_{name}));")
    for i, q in enumerate(fast_hold.SITES):
        d = f"data{i}"
        if q in fast_hold.GUARDED:
            rows.append(f" sg13cmos5l_dlygate4sd1_1 hold_guard_{i} (.A({d}), .X(guard{i}));")
            d = f"guard{i}"
        rows.append(f" sg13cmos5l_dfrbpq_1 ff{i} (.D({d}), .CLK(clk), .Q(\\{q} ));")
    rows += [" sg13cmos5l_dlygate4sd3_1 hold1 (.A(\\lane0.partial[18] ), .X(delayed));",
             " sg13cmos5l_inv_1 invert (.A(delayed), .Y(inv));"]
    before = "\n".join(rows)
    path = tmp_path / "start.nl.v"
    path.write_text(before)
    fast_hold.write_fast(path, tmp_path)
    captures = (tmp_path / "captures.txt").read_text().splitlines()
    assert len(captures) == len(fast_hold.SITES)
    after = before
    for name, (old, new) in fast_hold.DRIVERS.items():
        after = after.replace(f"{old} {name} ", f"{new} {name} ")
    for i, (q, line) in enumerate(zip(fast_hold.SITES, captures)):
        inst, port, *_ = line.split()
        if q in fast_hold.GUARDED:
            assert (inst, port) == (f"hold_guard_{i}", "A")
            net = f"data{i}"
        elif q == "lane0.partial[22]":
            assert (inst, port) == ("invert", "A")
            net = "delayed"
        else:
            assert (inst, port) == (f"ff{i}", "D")
            net = f"data{i}"
        after = after.replace(f"{inst} (.{port}({net})", f"{inst} (.{port}(new{i})")
        after += f"\n sg13cmos5l_buf_1 fastbuf_eco_{i} (.A({net}), .X(new{i}));"
    fast_hold.verify_fast(before, after)
    with pytest.raises(ValueError):
        fast_hold.verify_fast(before, after.replace(".A(data0)", ".A(data1)"))
    with pytest.raises(ValueError):
        fast_hold.verify_fast(before, after.replace(".CLK(clk)", ".CLK(new0)", 1))
    with pytest.raises(ValueError, match="guard"):
        fast_hold.verify_fast(before.replace("hold_guard_", "unexpected_"), after)


def test_data_path_repairs(tmp_path):
    def netlist(repaired):
        rows = []
        for name, sizes in RESIZE.items():
            rows.append(f" sg13cmos5l_{sizes[int(repaired)]} {name} (.A(a), .X(x_{name}));")
        for i, q in enumerate(SITES):
            data = f"d{i}"
            if repaired:
                data = f"buf{i}"
                rows.append(f" sg13cmos5l_buf_1 fifobuf_eco_{i} (.A(d{i}), .X({data}));")
            rows.append(f" sg13cmos5l_dfrbpq_1 ff{i} (.D({data}), .Q(\\{q} ), .CLK(clk));")
        return "\n".join(rows)

    before, after = netlist(False), netlist(True)
    path = tmp_path / "top.nl.v"
    path.write_text(before)
    write_recovery(path, tmp_path)
    assert (tmp_path / "captures.txt").read_text().splitlines() == [
        f"ff{i} D {x} {y} {orient}" for i, (x, y, orient) in enumerate(SITES.values())]
    verify_recovery(before, after)
    verify_recovery(before, after + "\n sg13cmos5l_decap_4 FILLER_0_0 ();")
    with pytest.raises(ValueError):
        verify_recovery(before, after + "\n sg13cmos5l_buf_1 unwanted (.A(d0), .X(extra));")
    for old, new in [("A(d0)", "A(d1)"), ("D(buf1)", "D(buf0)"), ("CLK(clk)", "CLK(buf0)"),
                     ("buf_1 wire2189", "buf_4 wire2189"), ("X(buf0)", "X(d0)")]:
        with pytest.raises(ValueError):
            verify_recovery(before, after.replace(old, new))
    with pytest.raises(ValueError):
        verify_recovery(before.replace("ff0", "ff1"), after)


def test_preserve_recovery_clock_routes(tmp_path):
    layout = tmp_path / "top.def"
    nets = [f"    - {name} + USE CLOCK + ROUTED Metal2 ( 0 0 ) RECT ( -5 0 5 10 ) ;"
            for name in reversed(LOCKED)]
    layout.write_text(f"\nNETS {len(nets)} ;\n" + "\n".join(nets) + "\nEND NETS\n")
    write_locks(layout, tmp_path)
    assert (tmp_path / "locked.txt").read_text().splitlines() == [
        name + " {-5 0 5 10}" for name in LOCKED]
    layout.write_text(layout.read_text().replace("USE CLOCK", "USE SIGNAL", 1))
    with pytest.raises(ValueError):
        write_locks(layout, tmp_path)


@pytest.mark.parametrize("corner", HOLD_FLOORS)
@pytest.mark.parametrize("kind,limits", [("min", HOLD_FLOORS), ("max", SETUP_FLOORS)])
def test_enable_and_fifo_limits(corner, kind, limits):
    tree = {}
    for lane in range(2):
        for bit in range(8):
            signals = [f"lane{lane}.txq.data[{i}][{bit}]" for i in range(8)]
            signals += [f"lane{lane}.stream.tx_head[{bit}]",
                        f"lane{lane}.rx_mail[{bit}]" if lane == 0 else f"lane0.route_data[{bit}]"]
            for q in signals:
                tree[f"ff{len(tree)}"] = ("dfrbpq_1", "leaf", q)
    groups = fifo_paths(tree)
    gate, *fifo = limits[corner]
    reports = []
    for (direction, (starts, ends)), slack in zip(groups.items(), fifo):
        assert len(starts) == 8 and len(ends) == 72
        reports.append(direction + "\n" + "".join(
            f"Startpoint: {sorted(starts)[i%8]}\nEndpoint: {end}\nPath Type: {kind}\n{slack:.6f} slack (MET)\n"
            for i, end in enumerate(ends)))
    check_path_margins(corner, kind, gate, groups, reports)
    with pytest.raises(ValueError, match="enable"):
        check_path_margins(corner, kind, gate - 0.001, groups, reports)
    for i in range(2):
        bad = reports.copy()
        bad[i] = bad[i].replace(f"{fifo[i]:.6f}", "0.300000", 1)
        with pytest.raises(ValueError, match="below"):
            check_path_margins(corner, kind, gate, groups, bad)
    with pytest.raises(ValueError, match="coverage"):
        check_path_margins(corner, kind, gate, groups, reports[::-1])
    with pytest.raises(ValueError, match="coverage"):
        check_path_margins(corner, kind, gate, groups, [reports[0].replace("Endpoint:", "", 1), reports[1]])


def test_tie_distance_and_fanout():
    resets = {f"r{i}": (f"t{i}", f"n{i}") for i in range(8)}
    locations = {name: (0, 0) for i in range(8) for name in (f"r{i}", f"t{i}")}
    locations["r6"] = (9000, 9000)
    locations["r7"] = (9000, 9001)
    groups = list(clusters(locations, resets))
    assert groups == [("r0", ["r1", "r2", "r3"]), ("r4", ["r5", "r6"])]


def test_tie_connectivity(tmp_path):
    layout = tmp_path / "placed.def"
    layout.write_text("""UNITS DISTANCE MICRONS 1000 ;
    - a sg13cmos5l_dfrbpq_1 + PLACED ( 0 0 ) N ;
    - b sg13cmos5l_dfrbpq_2 + PLACED ( 9000 0 ) FS ;
    - t1 sg13cmos5l_tiehi + PLACED ( 1000 0 ) FS ;
    - t2 sg13cmos5l_tiehi + PLACED ( 10000 0 ) N ;
    - n1 ( a RESET_B ) ( t1 L_HI ) + USE SIGNAL
    - n2 ( b RESET_B ) ( t2 L_HI ) + USE SIGNAL
""")
    path = tmp_path / "tie_groups.txt"
    write_groups(layout, path)
    assert path.read_text() == "a t1 n1 b t2 n2\n"
    assert freed_sites(layout) == [(10000, 0, "N")]
    placed = tmp_path / "filled.def"
    diode = "    - ANTENNA_1 sg13cmos5l_antennanp + PLACED ( {} 0 ) FS ;"
    for x in (9520, 10480, 10960):
        placed.write_text(diode.format(x))
        assert freed_sites(layout, placed) == []
    placed.write_text(diode.format(11440))
    assert freed_sites(layout, placed) == freed_sites(layout)
    for size, width in [(1, 4), (2, 5), (4, 8)]:
        cell = f"    - fastbuf_eco_1 sg13cmos5l_buf_{size} + SOURCE TIMING + PLACED"
        # An exact abutment is legal. A one-site overlap at either edge is not.
        for x in (10480 - width * 480, 11440):
            placed.write_text(f"{cell} ( {x} 0 ) N ;")
            assert freed_sites(layout, placed) == freed_sites(layout)
        for x in (10480 - (width - 1) * 480, 10960):
            placed.write_text(f"{cell} ( {x} 0 ) N ;")
            assert freed_sites(layout, placed) == []
    spacer = "    - RESET_GAP_1 sg13cmos5l_fill_2 + SOURCE DIST + PLACED ( 10480 0 ) N ;"
    placed.write_text(spacer)
    check_spacers(layout, placed)
    for bad in (spacer.replace("10480", "10000"), spacer.replace("fill_2", "decap_4"), ""):
        placed.write_text(bad)
        with pytest.raises(ValueError, match="Incorrect passive filler"):
            check_spacers(layout, placed)
    kept = (" sg13cmos5l_tiehi t1 (.L_HI(n1));\n"
            " sg13cmos5l_dfrbpq_1 a (.RESET_B(n1), .D(data));\n")
    initial = kept + (" sg13cmos5l_tiehi t2 (.L_HI(n2));\n"
                      " sg13cmos5l_dfrbpq_2 b (.RESET_B(n2));\n")
    final = kept + " sg13cmos5l_dfrbpq_2 b (.RESET_B(n1));\n"
    check_groups(layout, initial, final)
    for bad in (initial, final.replace("b (.RESET_B(n1)", "b (.RESET_B(n2)"), kept):
        with pytest.raises(ValueError, match="Routed high ties"):
            check_groups(layout, initial, bad)
    layout.write_text(layout.read_text().replace("( t2 L_HI )", "( t2 L_LO )"))
    with pytest.raises(ValueError, match="private high tie"):
        write_groups(layout, path)


def test_fifo_setup_budget_and_guard_coverage():
    from scripts.hold_eco import fifo_padding
    long = "sg13cmos5l_dlygate4sd3_1"
    short = "sg13cmos5l_dlygate4sd1_1"
    report = ""
    for lane in range(2):
        for kind in ("min", "max"):
            report += f"FIFO_PREVIEW RX{lane}-TX{1-lane} {kind}\n"
            for i in range(72):
                slack = (0.34 if i == 0 else 0.8) if kind == "min" else 15.10
                report += f"Endpoint: ff{lane}_{i} (clocked)\n {slack} slack (MET)\n"
    plan = fifo_padding(report)
    extracted = report.replace("0.34 slack", "0.583 slack")
    assert margin_hold.fifo_reserve(extracted) == {("ff1_0", "D"): 1}
    assert not margin_hold.fifo_reserve(extracted.replace("15.1 slack", "14.68 slack"))
    with pytest.raises(ValueError, match="coverage"):
        margin_hold.fifo_reserve(extracted.replace("ff1_0", "ff1_1", 1))
    assert plan == {"ff0_0/D": [short, short], "ff1_0/D": [long, short]}
    slow = "D_MARGIN ff0_0/D 0.77 2.64\nD_MARGIN ff1_0/D 0.81 3.39\n"
    assert fifo_padding(report, slow) == {"ff1_0/D": [long]}
    with pytest.raises(ValueError, match="Missing slow"):
        fifo_padding(report, slow.replace("ff0_0", "other"))
    assert "ff1_0/D" not in fifo_padding(report.replace("15.1 slack", "14.71 slack"))
    with pytest.raises(ValueError, match="coverage"):
        fifo_padding(report.replace("ff0_3", "ff0_4", 1))
    nets = """
    - d ( ff1_0 D ) ( hold_guard_2 X ) + USE SIGNAL
    - a ( hold_guard_2 A ) ( hold_guard_1 X ) + USE SIGNAL
"""
    row = dict(pin="ff1_0/D", master=f"{long} {short}", min_hold_ns=".175",
               trim_hold_ns=".183", trim_setup_ns="8.1")
    guards = {"hold_guard_1": long, "hold_guard_2": short}
    check_padding([row], nets, guards, {row["pin"]: [long, short]})
    with pytest.raises(ValueError, match="Missing FIFO guard"):
        check_padding([row], nets, guards, plan)
    with pytest.raises(ValueError, match="Unexpected routed"):
        check_padding([row], nets, dict(guards, hold_guard_1=short), {row["pin"]: [long, short]})


def test_local_hold_padding():
    short = "sg13cmos5l_dlygate4sd1_1"
    long = "sg13cmos5l_dlygate4sd3_1"
    guards = {"hold_guard_1": short, "hold_guard_2": long}
    nets = """
    - d ( reg D ) ( hold_guard_1 X ) + USE SIGNAL
    - a ( hold_guard_2 X ) ( lane0.sram_lo A_DIN[1] ) + USE SIGNAL
"""
    a = dict(pin="reg/D", master=short, min_hold_ns=".090", trim_hold_ns=".124", trim_setup_ns="2.25")
    b = dict(pin="lane0.sram_lo/A_DIN[1]", master=long, min_hold_ns=".074",
             trim_hold_ns=".080", trim_setup_ns="2.65")
    check_padding([a, b], nets, guards)
    ram = dict(b, master=short, min_hold_ns=".100", trim_hold_ns=".209")
    check_padding([a, ram], nets, dict(guards, hold_guard_2=short))
    with pytest.raises(ValueError, match="Invalid projected"):
        check_padding([a, dict(ram, trim_hold_ns=".210")], nets, dict(guards, hold_guard_2=short))
    for change in (dict(trim_hold_ns=".170"), dict(trim_setup_ns="2.24"),
                   dict(trim_hold_ns="nan"), dict(master=long)):
        with pytest.raises(ValueError, match="Invalid projected"):
            check_padding([{**a, **change}, b], nets, guards)
    with pytest.raises(ValueError, match="Unexpected routed"):
        check_padding([a, b], nets.replace("( reg D )", "( reg D ) ( other D )"), guards)
    with pytest.raises(ValueError, match="Incomplete routed"):
        check_padding([a, b], nets.replace("hold_guard_1", "missing"), guards)


def test_signal_branch_audit():
    from scripts.hold_eco import check_branches
    initial = """    - x ( a X ) ( lane0.sram_hi A_REN ) + USE SIGNAL ;
    - y ( b Y ) ( lane1.exec_gate GATE ) + USE SIGNAL ;
    - z ( c X ) ( ANTENNA_1 A ) ( d A ) ( e B ) + USE SIGNAL ;
"""
    routed = """    - x ( a X ) ( buf0 A ) + USE SIGNAL ;
    - y ( b Y ) ( buf1 A ) + USE SIGNAL ;
    - z ( c X ) ( buf2 A ) ( e B ) + USE SIGNAL ;
    - n0 ( buf0 X ) ( lane0.sram_hi A_REN ) + USE SIGNAL ;
    - n1 ( buf1 X ) ( lane1.exec_gate GATE ) + USE SIGNAL ;
    - n2 ( buf2 X ) ( ANTENNA_1 A ) ( d A ) + USE SIGNAL ;
"""
    added = {"buf0", "buf1", "buf2"}
    check_branches(initial, routed, added)
    guarded = routed.replace("( buf0 A )", "( hold_guard_0 A )") + (
        "    - middle ( hold_guard_0 X ) ( buf0 A ) + USE SIGNAL ;\n")
    isolated = check_branches(initial, guarded, added, {"hold_guard_0"})
    assert isolated == {"lane0.sram_hi/A_REN": "buf0/A"}
    long = "sg13cmos5l_dlygate4sd3_1"
    row = dict(pin="lane0.sram_hi/A_REN", master=long, min_hold_ns=".01",
               trim_hold_ns=".26", trim_setup_ns="9")
    check_padding([row], guarded, {"hold_guard_0": long}, isolated=isolated)
    with pytest.raises(ValueError, match="Shared timing guard"):
        check_branches(initial, guarded.replace("( buf0 A )", "( buf0 A ) ( tap B )"),
                       added, {"hold_guard_0"})
    shared = initial.replace("( a X )", "( a X ) ( repeater A )")
    check_branches(shared, routed.replace("( a X )", "( a X ) ( repeater A )"), added)
    with pytest.raises(ValueError, match="Changed signal loads"):
        check_branches(shared, routed, added)
    with pytest.raises(ValueError, match="Changed signal loads"):
        check_branches(initial, routed.replace("d A", "g A"), added)
    with pytest.raises(ValueError, match="Missing enable"):
        check_branches(initial, routed, {"buf2"})


def test_two_stage_hold_branch():
    long = "sg13cmos5l_dlygate4sd3_1"
    path = dict(pin="ff/D", master=long, min_hold_ns="-.1", trim_hold_ns="-.1", trim_setup_ns="3.4")
    guards = {"hold_guard_1": long, "hold_guard_2": long}
    nets = """
    - out ( hold_guard_2 X ) ( ff D ) + USE SIGNAL
    - mid ( hold_guard_1 X ) ( hold_guard_2 A ) + USE SIGNAL
    - src ( other B ) ( driver Y ) ( hold_guard_1 A ) + USE SIGNAL
"""
    check_padding([path], nets, guards)
    deep = dict(path, min_hold_ns="-.27", trim_hold_ns="-.27", trim_setup_ns="4.15")
    chain = nets.replace("hold_guard_1 A", "hold_guard_0 A") + (
        "    - ext ( hold_guard_0 X ) ( hold_guard_1 A ) + USE SIGNAL ;\n")
    check_padding([deep], chain, dict(guards, hold_guard_0=long))
    fourth = dict(path, min_hold_ns="-.47", trim_hold_ns="-.47", trim_setup_ns="4.90")
    fourth_net = chain.replace("hold_guard_0 A", "hold_guard_3 A") + (
        "    - ext2 ( hold_guard_3 X ) ( hold_guard_0 A ) + USE SIGNAL ;\n")
    check_padding([fourth], fourth_net, dict(guards, hold_guard_0=long, hold_guard_3=long))
    with pytest.raises(ValueError, match="Invalid projected"):
        check_padding([dict(deep, trim_setup_ns="4.14")], chain, dict(guards, hold_guard_0=long))
    with pytest.raises(ValueError, match="Invalid projected"):
        check_padding([dict(path, trim_setup_ns="3.39")], nets, guards)
    with pytest.raises(ValueError, match="Incomplete routed"):
        check_padding([path], nets.replace("hold_guard_2 A", "other A"), guards)
    with pytest.raises(ValueError, match="Unexpected routed"):
        check_padding([path], nets, dict(guards, hold_guard_1="sg13cmos5l_dlygate4sd1_1"))


def test_sram_setup_selection():
    path = """Startpoint: lane1.sram_lo (clocked by clk)
   0.065000    0.42    8.9 ^ wire1/X (sg13cmos5l_buf_1)
   0.030000    0.31    9.2 v logic/Y (sg13cmos5l_inv_1)
   0.029999    0.27    9.5 ^ local/X (sg13cmos5l_buf_1)
   0.080000    0.42    9.9 v other/Y (sg13cmos5l_nand4_1)
   0.080000    0.55   10.4 ^ strong/X (sg13cmos5l_buf_2)
                       10.4   data arrival time
   0.090000    0.21   18.0 ^ clock/X (sg13cmos5l_buf_1)
                       {}   slack (MET)
"""
    def select(slack):
        return setup_drivers("SETUP_BEGIN\n" + path.format(slack) + "SETUP_END")

    assert select(0.9) == {"wire1": ("buf", 4), "logic": ("inv", 2)}
    assert select(2.149) == select(0.9)
    assert select(2.15) == {}
    with pytest.raises(ValueError, match="Missing SRAM"):
        setup_drivers(path.format(1.0))


def test_output_setup_driver():
    report = """OUTPUT_BEGIN
Startpoint: launch
Endpoint: uio_oe[6] (output port clocked by clk)
   0.061000 0.2 2.0 ^ fanout1/X (sg13cmos5l_buf_1)
   0.067000 0.3 3.0 v fanout2/X (sg13cmos5l_buf_1)
   0.080000 0.3 4.0 v fanout3/X (sg13cmos5l_buf_2)
   0.090000 0.2 5.0 ^ wire4/X (sg13cmos5l_buf_1)
OUTPUT_END
DATA_BEGIN
Startpoint: other
Endpoint: uio_out[4] (output port clocked by clk)
   0.052000 0.2 2.0 ^ fanout5/X (sg13cmos5l_buf_1)
   0.051999 0.2 2.0 ^ fanout6/X (sg13cmos5l_buf_1)
DATA_END"""
    assert output_drivers(report) == {f"fanout{i}": ("buf", 2) for i in (1, 2, 5)}
    with pytest.raises(ValueError, match="Missing output data"):
        output_drivers(report.replace("DATA_END", ""))
    with pytest.raises(ValueError, match="Missing output"):
        output_drivers(report.replace("uio_oe", "uio_out"))


def test_sram_setup_audit(tmp_path):
    initial = ("sg13cmos5l_buf_1 wire1 ();\nsg13cmos5l_inv_1 \\lane1.invert ();\n"
               "sg13cmos5l_buf_2 \\clkbuf_1_lane0.exec_clk ();")
    final = initial.replace("buf_1 wire1", "buf_4 wire1").replace("buf_2 ", "buf_1 ")
    (tmp_path / "setup.txt").write_text("wire1 buf 4\n")
    check_setup_drivers(tmp_path, initial, final)
    with pytest.raises(ValueError, match="Unexpected signal"):
        check_setup_drivers(tmp_path, initial, final.replace("inv_1", "inv_2"))
    with pytest.raises(ValueError, match="Invalid setup"):
        check_setup_drivers(tmp_path, final, final)


def test_post_trim_hold_screen():
    report = """BEGIN min
a/D (ff) 1 1 0.031534 (MET)
b/A_DIN[6] (ram) 1 1 0.085082 (MET)
c/D (ff) 1 1 0.120000 (MET)
END min
BEGIN max
c/D (ff) 1 1 1.100000 (MET)
b/A_DIN[6] (ram) 1 1 4.300000 (MET)
a/D (ff) 1 1 5.000000 (MET)
END max
"""
    fast = endpoints(report)
    other = endpoints(report.replace("0.031534", "0.400000").replace("5.000000", "2.200000"))
    assert list(candidates([fast, other, other])) == [
        ("a/D", 0.031534, 2.2), ("b/A_DIN[6]", 0.085082, 4.3)]
    with pytest.raises(ValueError, match="Mismatched"):
        endpoints(report.replace("a/D", "b/D", 1))
    with pytest.raises(ValueError, match="three corners"):
        list(candidates([fast, other]))
    for bad in (report.replace("5.000000", "1.999999"), report.replace("a/D", "gate/GATE")):
        with pytest.raises(ValueError, match="Review short path"):
            list(candidates([endpoints(bad)] * 3))


def test_post_trim_hold_connection(tmp_path):
    step = tmp_path / "02-project-padhold"
    route = tmp_path / "01-project-routeclocks"
    step.mkdir()
    route.mkdir()
    (step / "targets.txt").write_text("mem/A_DIN[6]\n")
    (step / "added.txt").write_text("hold_margin_1\n")
    (route / "chip.def").write_text(
        "\nNETS 1 ;\n    - data ( mux X ) ( mem A_DIN[6] ) + USE SIGNAL ;\nEND NETS\n")
    final = tmp_path / "final.def"
    data = """
NETS 2 ;
    - data ( hold_margin_1 X ) ( mem A_DIN[6] ) + USE SIGNAL ;
    - short ( mux X ) ( hold_margin_1 A ) + USE SIGNAL ;
END NETS
"""
    final.write_text(data)
    assert check_margin(tmp_path, final) == {"hold_margin_1"}
    for bad in (data.replace("mux X", "other X"), data.replace("[6]", "[5]"),
                data.replace("( mux X )", "( mux X ) ( reg D )")):
        final.write_text(bad)
        with pytest.raises(ValueError, match="ost-trim"):
            check_margin(tmp_path, final)


def test_clock_via_and_patch(tmp_path):
    path = tmp_path / "chip.def"
    text = """
NETS 1 ;
    - clk ( PIN clk ) ( buf A ) + USE CLOCK + NONDEFAULTRULE CTS_NDR_0
      + ROUTED Metal2 TAPER ( 40 80 ) Via2_YY
      NEW Metal2 TAPER ( 40 80 ) RECT ( -100 -570 100 0 ) ;
END NETS
"""
    path.write_text(text)
    reference = clock_route(path, fixed=False)
    with pytest.raises(ValueError, match="not fixed"):
        clock_route(path)
    fixed = text.replace("ROUTED", "FIXED")
    path.write_text(fixed)
    assert clock_route(path) == reference
    write_patches(path, tmp_path / "patch")
    assert (tmp_path / "patch").read_text().split() == ["-100", "-570", "100", "0"]
    for before, after in (("40 80", "40 85"), ("Via2_YY", "Via2_XY"), ("-570", "-510"),
                          ("buf A", "other A"), ("CTS_NDR_0", "CTS_NDR_1")):
        path.write_text(fixed.replace(before, after))
        assert clock_route(path) != reference


def test_only_local_single_load_data(tmp_path):
    path = tmp_path / "chip.def"
    text = f"""UNITS DISTANCE MICRONS 1000 ;
COMPONENTS 3 ;
    - hold9 {CELL} + PLACED ( 1000 2000 ) N ;
    - src driver + PLACED ( 0 2000 ) N ;
    - dst flop + PLACED ( 9000 2000 ) N ;
END COMPONENTS
NETS 2 ;
    - a ( src X ) ( hold9 A ) + USE SIGNAL ;
    - x ( hold9 X ) ( dst D ) + USE SIGNAL ;
END NETS
"""
    path.write_text(text)
    assert local_holds(path) == {"hold9"}
    for before, after in (("hold9", "hold_half_tx9"), ("9000", "90000"),
                          ("SIGNAL", "CLOCK"), ("flop", "sg13cmos5l_lgcp_1"),
                          ("dst D )", "dst D ) ( dst2 D )"), ("src X", "PIN din")):
        path.write_text(text.replace(before, after))
        assert not local_holds(path)


def test_critical_data_sizing():
    from scripts.select_holds import critical_drivers

    setup = {"wire9": ("buf", 2)}
    paths = """
    0.52 5.12 ^ fanout2/X (sg13cmos5l_buf_1)
    0.24 6.20 v wire7/X (sg13cmos5l_buf_1)
    0.37 6.57 ^ wire8/X (sg13cmos5l_buf_2)
    0.40 7.00 ^ wire9/X (sg13cmos5l_buf_2)
    0.61 7.61 v _40_/Y (sg13cmos5l_nor4_1)
    0.26 7.87 v _41_/Y (sg13cmos5l_nor4_1)
    0.52 8.39 ^ clkbuf_1/X (sg13cmos5l_buf_1)
RAM_MARGIN ram/D 0.34 4.33
    0.62 9.01 ^ wire11/X (sg13cmos5l_buf_1)
"""
    assert critical_drivers(paths, setup) == {"wire8": 2}
    assert setup == {"fanout2": ("buf", 4), "wire7": ("buf", 2),
                     "wire9": ("buf", 4), "_40_": ("nor4", 2)}


def test_sni_setup_buffer_selection():
    from scripts.select_holds import launch_buffers
    report = """
    0.520012    5.1222 ^ fanout2/X (sg13cmos5l_buf_1)
    0.347654    8.2442 v fanout3/X (sg13cmos5l_buf_2)
    0.520012    5.1222 ^ fanout4/X (sg13cmos5l_buf_1)
    0.273432    8.2442 v fanout5/X (sg13cmos5l_buf_1)
    0.527612    2.1300 ^ clkbuf_1/X (sg13cmos5l_buf_1)
    """
    layout = "\n".join(f"    - {name} cell + PLACED ( {x} 3780 ) N ;"
                       for name, x in (("fanout2", 0), ("fanout3", 2400),
                                       ("fanout4", 6240), ("fanout5", 8160),
                                       ("clkbuf_1", 12000), ("end", 16000)))
    assert launch_buffers([report], layout) == {"fanout2": 1, "fanout3": 2}


def test_estimate_excludes_clock_and_memory():
    path = """PROBE hold9/X
Endpoint: reg1 (rising edge-triggered flip-flop)
    0.245000   1.200000 ^ hold9/X (sg13cmos5l_dlygate4sd3_1)
    0.340000   slack (MET)
"""
    assert probe(path, {"hold9"})["hold9"] == pytest.approx(0.095)
    for macro in ("lane0.sram", "lane0.sram_lo", "lane1.sram_hi"):
        assert not probe(path.replace("reg1", macro), {"hold9"})
    assert not probe(path.replace("flip-flop", "clock gating-check"), {"hold9"})


@pytest.mark.parametrize("banks", [1, 2, 4])
def test_storage_gate_ownership(tmp_path, banks):
    """Swapping clocks must fail even if the design has the right gate count."""
    channel = tmp_path / "protocol_channel.v"
    channel.write_text("// `define FIFO_BANKS 2\n" if banks == 1 else f"`define FIFO_BANKS {banks}\n")
    config = {"VERILOG_FILES": [str(channel)]}
    assert fifo_banks(config) == banks
    cells = []
    for lane in range(2):
        for queue in ("txq", "rxq"):
            for index in range(banks):
                name = f"lane{lane}.{queue}"
                if banks > 1:
                    name += f".bank[{index}]"
                net = f"{queue}_{lane}_{index}"
                cells.append(f"sg13cmos5l_lgcp_1 {name}.store_gate (.GCLK({net}));")
                cells.append(f"sg13cmos5l_buf_2 buf_{net} (.A({net}), .X(leaf_{net}));")
                for word in range(8 // banks):
                    data = f"data[{word}]" if banks == 1 else f"word[{word}].value"
                    for bit in range(8):
                        cells.append(f"sg13cmos5l_dfrbpq_1 ff{len(cells)} "
                                     f"(.CLK(leaf_{net}), .Q({name}.{data}[{bit}]));")
    netlist = "\n".join(cells)
    check_bank_clocks(clock_sources(netlist)[0], banks)
    other = "rxq_0_0" if banks == 1 else "txq_0_1"
    swapped = netlist.replace(".CLK(leaf_txq_0_0)", f".CLK(leaf_{other})", 1)
    with pytest.raises(ValueError, match="on 1 flops"):
        check_bank_clocks(clock_sources(swapped)[0], banks)


def test_unique_hold_destinations():
    # The shared candidate overlaps two otherwise independent removals.
    sinks = destinations("""SINKS hold1/X ff0/D
SINKS hold2/X ff0/D
SINKS hold3/X ff0/D ff1/D
SINKS hold4/X ff1/D
SINKS hold5/X ff2/D
SINKS hold6/X ff1/D
""")
    scores = dict(hold1=0.115, hold2=0.120, hold3=0.250, hold4=0.110,
                  hold5=0.109999, hold6=0.110)
    assert one_per_destination(scores, sinks) == {"hold2", "hold4"}
    assert one_per_destination({"hold3": 0.113}, sinks) == {"hold3"}


def test_packet_clock_ownership():
    cells = []
    for lane in range(2):
        packet = f"lane{lane}.packet_gate"
        cells.append(f"sg13cmos5l_lgcp_1 {packet} (.CLK(core), .GCLK(pkt{lane}));")
        for field in ("poly", "seed", "complement", "residue"):
            prefix = f"lane{lane}.stream.{field}"
            net = f"{field}{lane}"
            cells.append(f"sg13cmos5l_lgcp_1 {prefix}_gate (.CLK(pkt{lane}), .GCLK({net}));")
            cells.append(f"sg13cmos5l_buf_2 buf_{net} (.A({net}), .X(leaf_{net}));")
            for bit in range(32):
                cells.append(f"sg13cmos5l_dfrbpq_1 ff{len(cells)} "
                             f"(.CLK(leaf_{net}), .Q({prefix}[{bit}]));")
    text = "\n".join(cells)
    check_packet_clocks(*clock_sources(text))
    with pytest.raises(ValueError, match="parent"):
        check_packet_clocks(*clock_sources(text.replace(".CLK(pkt0)", ".CLK(pkt1)", 1)))
    with pytest.raises(ValueError, match="configuration"):
        check_packet_clocks(*clock_sources(text.replace(".CLK(leaf_poly0)", ".CLK(leaf_seed0)", 1)))


def test_packet_bank_ownership():
    flops = packet_registers()
    parents = {}
    for n in range(2):
        parent = f"lane{n}.packet_gate"
        parents[parent] = "core_gate"
        assert list(flops.values()).count(parent) == 25
        for name, bits in (("setup", 104), ("bytes", 73), ("report", 59), ("symbol", 76),
                           ("count", 11)):
            gate = f"lane{n}.stream.{name}_gate"
            parents[gate] = parent
            assert list(flops.values()).count(gate) == bits
    check_packet_banks(flops, parents)
    with pytest.raises(ValueError, match="parent"):
        check_packet_banks(flops, {**parents, "lane1.stream.bytes_gate": "lane0.packet_gate"})
    for word in ("gaps", "zero_time", "cooldown"):
        q = f"lane1.stream.{word}[0]"
        with pytest.raises(ValueError, match=word):
            check_packet_banks({**flops, q: "lane1.packet_gate"}, parents)


def test_audit_hold_reports(tmp_path):
    pins = tmp_path / "destinations.csv"
    scores = tmp_path / "selection.csv"
    pins.write_text("cell,destination\nhold1,a/D\nhold2,b/D\n")
    scores.write_text("cell,single_ns,joint_ns,projected_ns,confirmed_ns,remove\n"
                      "hold1,0.125,0.110,0.170,0.110,1\nhold2,0.120,0.117,0.176,0.117,1\n")
    removed = {"hold1", "hold2"}
    check_selection(tmp_path, removed)
    with pytest.raises(ValueError, match="disagree"):
        check_selection(tmp_path, {"hold1"})
    pins.write_text(pins.read_text().replace("a/D", "b/D"))
    with pytest.raises(ValueError, match="repeated"):
        check_selection(tmp_path, removed)
    pins.write_text("cell,destination\nhold1,a/D\nhold2,b/D\n")
    original = scores.read_text()
    scores.write_text(original.replace("0.170", "0.169"))
    with pytest.raises(ValueError, match="Trimmed-clock screen"):
        check_selection(tmp_path, removed)
    scores.write_text(original.replace("0.110,1", "0.109,1"))
    with pytest.raises(ValueError, match="guard failed"):
        check_selection(tmp_path, removed)


def test_register_rewire_reserve():
    ff = "sg13cmos5l_dfrbpq_1"
    assert not clears_guard(0.113355, ff)
    assert clears_guard(0.120, ff)
    assert clears_guard(0.110, "sg13cmos5l_nand2_1")
    assert not clears_guard(float("inf"), ff)


def test_extracted_hold_guard():
    owners = {"u/D": "hold1", "v/GATE": "hold2", "ANTENNA_1/A": "hold2"}
    text = "HOLD_MARGIN u/D 0.110\nHOLD_MARGIN v/GATE 0.20\nHOLD_MARGIN ANTENNA_1/A inf\n"
    assert check_removed_pins(text, owners) == (2, 0.110)
    with pytest.raises(ValueError, match="Incomplete"):
        check_removed_pins("", owners)
    for bad in ("0.106445", "inf", "nan"):
        with pytest.raises(ValueError, match="missed the hold guard"):
            check_removed_pins(text.replace("0.110", bad), owners)
    with pytest.raises(ValueError, match="no timed destination"):
        check_removed_pins(text, {**owners, "ANTENNA_1/A": "hold3"})
