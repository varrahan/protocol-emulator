# SPDX-License-Identifier: Apache-2.0
"""Regression checks for physical selection and clock preservation."""
import pytest

from scripts.check_clocks import (check_bank_clocks, check_packet_clocks, check_removed_pins,
                                  check_packet_banks, clock_sources, fifo_banks, packet_registers)
from scripts.hold_eco import check_margin, check_selection, clock_route, write_patches
from scripts.hold_margin import candidates, endpoints
from scripts.select_holds import CELL, clears_guard, destinations, local_holds, one_per_destination, probe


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
                      "hold1,0.125,0.110,0.160,0.110,1\nhold2,0.120,0.117,0.166,0.117,1\n")
    removed = {"hold1", "hold2"}
    check_selection(tmp_path, removed)
    with pytest.raises(ValueError, match="disagree"):
        check_selection(tmp_path, {"hold1"})
    pins.write_text(pins.read_text().replace("a/D", "b/D"))
    with pytest.raises(ValueError, match="repeated"):
        check_selection(tmp_path, removed)
    pins.write_text("cell,destination\nhold1,a/D\nhold2,b/D\n")
    original = scores.read_text()
    scores.write_text(original.replace("0.160", "0.159"))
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
