# SPDX-License-Identifier: Apache-2.0
from pathlib import Path

import pytest

from pec import assemble, compile_protocol, golden


EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"
PINS = "input SCK=P0; input MOSI=P1; output MISO=P2; input CS=P3;"
RX = "let rx=spi.receive(8);"


def source(body, declarations=""):
    return f"protocol Test {{ clock 60MHz; {PINS} {declarations} loop {{ {body} }} }}"


@pytest.mark.parametrize("name, rows, padding", [
    ("spi_responder", 14, 2), ("spi_accumulator", 8, 0),
])
def test_spi_schedules(name, rows, padding):
    text = (EXAMPLES_DIR / f"{name}.pe").read_text()
    expected = golden(name)
    for optimized in (False, True):
        c = compile_protocol(text, optimize=optimized)
        assert assemble(c.assembly) == expected
        assert f"Code {rows}/256 rows" in c.report and f"{padding} padding rows" in c.report
        assert f"Free SRAM {2048 - rows * 8} bytes" in c.report
        assert "..unbounded clocks" in c.report
        assert "reply issue 3 clocks" in c.report
    # The first falling edge must be observed strictly after descriptor issue.
    valid = text.replace("clock 60MHz;", "clock 60MHz; spi_clock 7500kHz;")
    assert assemble(compile_protocol(valid).assembly) == expected
    with pytest.raises(ValueError, match="edge gap of at least 4"):
        compile_protocol(valid.replace("7500kHz", "7501kHz"))


def test_buffer_example_and_cli():
    path = EXAMPLES_DIR / "buffer_check.pe"
    optimized = compile_protocol(path.read_text())
    original = compile_protocol(path.read_text(), optimize=False)
    for result in (optimized, original):
        assert "Normal loop 39..41 clocks" in result.report
        assert "Buffer scratch SRAM [2040, 2048)" in result.report
    assert "Code 14/256" in optimized.report and "Code 16/256" in original.report
    assert "Fused 2 rows" in optimized.report
    assert "staged=R0, checked=R0" in optimized.report
    assert "staged=R0, checked=R1" in original.report


@pytest.mark.parametrize("ticks, saved", [(1, 1), (65535, 1), (65536, 0)])
def test_timed_fusion_preserves_edges(ticks, saved):
    text = source(f"delay {ticks}cycles; MISO=LOW; MISO=HIGH;")
    opt = compile_protocol(text)
    base = compile_protocol(text, optimize=False)
    for result in (opt, base):
        assert f"Normal loop {ticks + 3} clocks" in result.report
    assert f"Fused {saved} rows" in opt.report
    if saved:
        assert f"when=after:{ticks + 1}" in opt.assembly
    assert opt.assembly.index("pins=-0--") < opt.assembly.index("pins=-1--")


def test_fusion_keeps_branch_targets_and_guard_order():
    snippet = RX + "delay 5cycles; sum+=rx; MISO=HIGH; spi.send(sum);"
    plain = compile_protocol(source(snippet, "var sum=0;"))
    guarded = compile_protocol(source("timeout 1ms;" + snippet, "var sum=0;"))
    assert "Fused 2 rows" in plain.report
    assert "add R0 pins=-1-- when=after:7" in plain.assembly
    assert "Fused 1 rows" in guarded.report
    assert "add R0 when=after:6\n    nop pins=-1--" in guarded.assembly
    for result in (plain, guarded):
        assert "reply issue 9 clocks" in result.report
    branch = compile_protocol(source("if CS==LOW { delay 1us; } MISO=HIGH;"))
    assert "Fused 0 rows" in branch.report
    assert "Normal loop 3..63 clocks" in branch.report


def test_nonoverlapping_register_lifetimes():
    variables = "var a=0; var b=0; var c=0; var d=0; var e=0;"
    body = RX + "".join(f"{v}=rx; spi.send({v});" for v in "abcde")
    c = compile_protocol(source(body, variables))
    assert "a=R0, b=R0, c=R0, d=R0, e=R0" in c.report
    with pytest.raises(ValueError, match="four byte registers"):
        compile_protocol(source(body, variables), optimize=False)
    assert "Registers 0/4" in compile_protocol(source("delay 1us;", variables)).report


@pytest.mark.parametrize("body", [
    "a=rx; b=rx; spi.send(a);",  # dead write to b must not clobber a
    "a=rx; if CS==LOW { b=rx; } spi.send(a); spi.send(b);",
    "a=rx; repeat 2 { spi.send(a); b=rx; spi.send(b); }",
    "a+=rx; b+=rx;",  # values survive the loop backedge
    "a=rx; b=rx; match rx { 1=>spi.send(a); 0=>spi.send(b); default=>spi.send(rx); }",
])
def test_interference(body):
    c = compile_protocol(source(RX + body, "var a=0; var b=0;"))
    assert "Registers 2/4" in c.report


def test_abort_before_assignment_keeps_previous_iteration_live():
    # a is read before its next definition. If a guard interrupts b's
    # lifetime, the next frame must still be able to read the original a.
    body = RX + "spi.send(a); b=rx; spi.send(b); a=rx;"
    vars_ = "var a=0; var b=0;"
    normal = compile_protocol(source(body, vars_))
    guarded = compile_protocol(source("abort when CS==HIGH;" + body, vars_))
    assert "a=R0, b=R0" in normal.report
    assert "a=R0, b=R1" in guarded.report


def test_tight_layout_includes_fusion_and_alignment():
    text = (EXAMPLES_DIR / "spi_responder.pe").read_text()
    full = text.replace("loop {", "buffer data[1936]; loop {")
    assert "Free SRAM 0 bytes" in compile_protocol(full).report
    with pytest.raises(ValueError, match="112 code bytes overlap"):
        compile_protocol(full.replace("1936", "1937"))
    tight = source("delay 2cycles; MISO=HIGH;", "buffer exact[2032];")
    assert "Free SRAM 0 bytes" in compile_protocol(tight).report
    with pytest.raises(ValueError, match="overlap"):
        compile_protocol(tight, optimize=False)


def test_byte_addresses_and_packet_costs():
    text = source("a[0]=42; let x=a[0]; b[1]=x; let y=b[1];",
                  "buffer a[1]; buffer b[3];")
    c = compile_protocol(text)
    assert "Buffer a SRAM [2047, 2048)" in c.report and "Buffer b SRAM [2044, 2047)" in c.report
    assert "Normal loop 27 clocks" in c.report
    assert "Free SRAM 1988 bytes" in c.report
    assert assemble(c.assembly) == assemble("""
        nop pins=zzzz sample=clear
        load 42
        store_packet address=2047
        read_packet address=2047
        copy
        store_packet address=2045
        read_packet address=2045 hit=0
    """)


INVALID_HARDWARE = [
    ("buffer x[0];", "delay 1us;", "buffer size"),
    ("buffer x[2000]; buffer y[49];", "delay 1us;", "remaining channel SRAM"),
    ("buffer x[2];", "x[2]=0;", "outside"),
    ("buffer x[2];", "let y=x[1];", "before reading"),
    ("buffer x[2];", RX + "x[0]=rx; spi.send(rx);", "overwritten"),
    ("buffer x[2];", "if CS==LOW { x[0]=1; }", "directly inside loop"),
    ("budget 1ms;", "wait CS==HIGH;", "unbounded"),
    ("spi_clock 1MHz;", RX + "wait CS==LOW; spi.send(rx);", "unbounded"),
    ("spi_clock 1MHz;", "delay 1us;", "command followed by a reply"),
]


@pytest.mark.parametrize("declarations, body, message", INVALID_HARDWARE)
def test_invalid_hardware_requests(declarations, body, message):
    with pytest.raises(ValueError, match=message):
        compile_protocol(source(body, declarations))


def test_branch_and_repeat_budget():
    body = "repeat 3 { if CS==LOW { delay 2cycles; } else { delay 4cycles; } }"
    # Entry + setup + 3 * (test + delay + decrement + branch) + loop jump.
    c = compile_protocol(source(body, "budget 24cycles;"))
    assert "Normal loop 18..24 clocks" in c.report
    with pytest.raises(ValueError, match="cannot guarantee budget of 23"):
        compile_protocol(source(body, "budget 23cycles;"))


def test_sparse_and_conditional_reply_paths():
    sparse = RX + "match rx { 1=>spi.send(8); 3=>spi.send(5); default=>spi.send(rx); }"
    assert "reply issue 2..4 clocks" in compile_protocol(source(sparse)).report
    body = RX + "if rx==0 { spi.send(1); } else { repeat 2 { delay 5cycles; } spi.send(2); }"
    assert "reply issue 3..18 clocks" in compile_protocol(source(body)).report
