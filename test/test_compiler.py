# SPDX-License-Identifier: Apache-2.0
"""Compare compiler output, generated assembly and frozen channel images."""
import hashlib
import subprocess

import pytest

from pec import PEC, PROGRAMS, ROOT, assemble, compile_protocol, golden
from test_optimizer import INVALID_HARDWARE, RX, source
from test_stdlib import INVALID_PROFILES, PROFILE_VARIANTS


EXAMPLES_DIR = ROOT / "examples"
PINS = "input SCK=P2; input MOSI=P0; output MISO=P3; input CS=P1;"
RECEIVE = "let rx = spi.receive(8);"


def protocol(body, declarations=PINS, clock="60MHz"):
    return f"protocol Test {{ clock {clock}; {declarations} loop {{ {body} }} }}"


def test_remapped_pins_and_out_of_order_dispatch():
    result = compile_protocol(protocol("""
        wait CS == LOW && SCK == LOW;
        abort when CS == HIGH;
        timeout 25us;
        let data = spi.receive(8);
        match data {
            0x43 => spi.send(0x99);
            default => spi.send(data);
            0x42 => spi.send(1);
        }
        wait CS == HIGH;
    """, clock="12_000kHz"))
    expected = assemble("""
        nop pins=zzzz sample=clear
        wait pins:-00-
        watch abort=--1- on_abort=0 timeout=300 on_timeout=done
        transfer source=edge clock=P2 rx=P0 finish_on_sample=1
        dispatch 1 when=byte:0xfe:0x42 hit=table miss=other
        other: copy hit=send
        .align 2
        table: load 1 hit=send
        load 0x99 hit=send
        send: transfer source=edge mode=3 clock=P2 tx=P3
        done: wait pins:--1- hit=0
    """)
    assert assemble(result.assembly) == expected


@pytest.mark.parametrize("second", [2, 7])
def test_unaligned_and_sparse_commands(second):
    result = compile_protocol(protocol(RECEIVE + f"""
        match rx {{
            1 => spi.send(8);
            {second} => spi.send(rx);
            default => spi.send(0);
        }}
    """))
    expected = assemble(f"""
        nop pins=zzzz sample=clear
        transfer source=edge clock=P2 rx=P0 finish_on_sample=1
        load 8 when=byte:1 hit=5 miss=3
        copy when=byte:{second} hit=5 miss=4
        load 0
        transfer source=edge mode=3 clock=P2 tx=P3 hit=0
    """)
    assert assemble(result.assembly) == expected


def test_register_compare_and_branches():
    result = compile_protocol(protocol(RECEIVE + """
        if rx != old { old = rx; } else { total ^= rx; }
        if rx == 0x01 { total += rx; }
        spi.send(total);
    """, PINS + "var old = 0; var total = 0;"))
    expected = assemble("""
        nop pins=zzzz sample=clear
        transfer source=edge clock=P2 rx=P0 finish_on_sample=1
        cmp R0
        nop when=!equal miss=5
        save R0 hit=6
        xor R1
        nop when=byte:1 miss=8
        add R1
        restore R1
        transfer source=edge mode=3 clock=P2 tx=P3 hit=0
    """)
    assert assemble(result.assembly) == expected


def test_gpio_repeat_and_timing():
    result = compile_protocol(protocol("""
        // Three iterations use a counter, regardless of the delay length.
        repeat 3 {
            if ENABLE == HIGH { LED = HIGH; } else { LED = LOW; }
            delay 100ns;
        }
        LED = Z;
        delay 65_536 cycles;
    """, "input ENABLE = P3; output LED = P1;"))
    expected = assemble("""
        nop pins=zzzz sample=clear
        set_count 3
        nop when=pins:1--- miss=4
        nop pins=--1- hit=5
        nop pins=--0-
        wait after:6
        dec
        nop when=count hit=2 miss=8
        nop pins=--z-
        wait after:65536 hit=0
    """)
    assert assemble(result.assembly) == expected


def test_guard_without_final_wait_disarms_on_success():
    result = compile_protocol(protocol("abort when CS == HIGH; timeout 1ms; delay 1us;"))
    expected = assemble("""
        nop pins=zzzz sample=clear
        watch abort=--1- on_abort=0 timeout=60000 on_timeout=4
        wait after:60
        watch hit=0
        wait pins:--1- hit=0
    """)
    assert assemble(result.assembly) == expected


def test_send_first_byte_while_clock_idle():
    result = compile_protocol(protocol("wait CS == LOW && SCK == LOW; spi.send(0x5a);"))
    expected = assemble("""
        nop pins=zzzz sample=clear
        wait pins:-00-
        load 0x5a
        transfer source=edge mode=0 clock=P2 tx=P3 hit=0
    """)
    assert assemble(result.assembly) == expected


INVALID_PROTOCOLS = [
    (protocol(""), "empty block"),
    (protocol("delay 1ns;"), "whole number"),
    (protocol("timeout 2ms;"), "65535"),
    (protocol("delay 0cycles;"), "1..65536"),
    (protocol("delay 1ms", clock="0Hz"), "positive clock"),
    (protocol("delay 1ms"), "expected ';'"),
    (protocol("wait CS == LOW && CS == HIGH;"), "repeated condition"),
    (protocol("wait MISO == HIGH;"), "must be an input"),
    (protocol("CS = HIGH;"), "must be an output"),
    (protocol("wait CLK == LOW;"), "undeclared pin"),
    (protocol(RECEIVE, "input SCK=P0;"), "undeclared pin 'MOSI'"),
    (protocol(RECEIVE, "input SCK=P0; input MOSI=P0;"), "already assigned"),
    (protocol(RECEIVE, "input SCK=P0; input SCK=P1;"), "duplicate name"),
    (protocol(RECEIVE + "spi.send(256);"), "0..255"),
    (protocol("let cmd = spi.receive(7);"), "8-bit command"),
    (protocol(RECEIVE + "let other = spi.receive(8);"), "one received byte"),
    (protocol("match rx {}"), "expected the name"),
    (protocol(RECEIVE + "match rx { 1=>spi.send(0); }"), "default"),
    (protocol(RECEIVE + "match rx { 1=>spi.send(0); 0x01=>spi.send(1); }"), "duplicate"),
    (protocol("repeat 0 { delay 1us; }"), "positive"),
    (protocol("repeat 2 { repeat 3 { delay 1us; } }"), "nested repeat"),
    (protocol("timeout 1us; timeout 1us;"), "one abort/timeout"),
    (protocol("if CS == LOW { " + RECEIVE + " }"), "directly inside loop"),
    (protocol(RECEIVE + "a+=rx; b+=rx; c+=rx; d+=rx; e+=rx;",
              PINS + "var a=0; var b=0; var c=0; var d=0; var e=0;"), "four"),
    (protocol("delay 1us;") + "@", "unexpected text"),
]


def test_row_overflow_reports_original_line():
    source = protocol("\n" + "delay 1us;\n" * 256)
    with pytest.raises(ValueError, match="full.pe:257:1:"):
        compile_protocol(source, filename="full.pe")


def compare(path, tmp_path, optimize, reference=None):
    command = [PEC, "compile", path, "--report"]
    if not optimize:
        command.append("--no-opt")
    binary = tmp_path / "out.bin"
    result = subprocess.run([*command, "-o", binary], capture_output=True, text=True, check=True)
    image = binary.read_bytes()
    if reference is not None:
        assert image == reference
    assert result.stdout == ""
    report = result.stderr
    assert f"Code {len(image)//8}/256 rows" in report
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert result.stderr == report
    assert assemble(result.stdout) == image
    return image


@pytest.mark.parametrize("optimize", [True, False])
@pytest.mark.parametrize("name", PROGRAMS)
def test_named_compilation(name, optimize, tmp_path):
    compare(EXAMPLES_DIR / "stdlib" / f"{name}.pe", tmp_path, optimize, golden(name))


@pytest.mark.parametrize("file", ["buffer_check", "spi_responder", "spi_accumulator", "i2c_tree",
                                  "sensor", "stdlib/i2c_target", "stdlib/i2c_read",
                                  "stdlib/jtag_idcode", "stdlib/can_tx",
                                  "stdlib/raw_tx", "stdlib/raw_rx"])
def test_additional_sources(file, tmp_path):
    for optimize in (False, True):
        reference = golden(file) if file in PROGRAMS else None
        compare(EXAMPLES_DIR / f"{file}.pe", tmp_path, optimize, reference)


@pytest.mark.parametrize("call,reference", PROFILE_VARIANTS)
def test_options(call, reference, tmp_path):
    path = tmp_path / "profile.pe"
    path.write_text(f"protocol Test {{ clock 60MHz; use {call}; }}")
    assert hashlib.sha256(compare(path, tmp_path, True)).hexdigest() == reference


VARS = "var a=0; var b=0;"
GUARD = "abort when CS==HIGH;"
USE_REGS = RX + "spi.send(a); b=rx; spi.send(b); a=rx;"


@pytest.mark.parametrize("text", [
    source(USE_REGS, VARS), source(GUARD + USE_REGS, VARS),
    source(RX + "delay 5cycles; a+=rx; MISO=HIGH; spi.send(a);", VARS),
    source("timeout 1ms;" + RX + "delay 5cycles; a+=rx; MISO=HIGH; spi.send(a);", VARS),
    source(RX + "a=rx; b=rx; spi.send(a);", VARS),
    source(RX + "a=rx; repeat 2 { spi.send(a); b=rx; spi.send(b); }", VARS),
    source(RX + "a=rx; if CS==LOW { b=rx; } spi.send(a); spi.send(b);", VARS),
    source(RX + "a=rx; b=rx; match rx {1=>spi.send(a); 0=>spi.send(b); default=>spi.send(rx);}", VARS),
    source(RX + "match rx {1=>spi.send(8); 3=>spi.send(5); default=>spi.send(rx);}"),
    source(RX + "if rx==0 { spi.send(1); } else { repeat 2 { delay 5cycles; } spi.send(2); }"),
    source("repeat 3 { if CS==LOW {delay 2cycles;} else {delay 4cycles;} }", "budget 24cycles;"),
    source("delay 65536cycles; MISO=LOW; MISO=HIGH;"),
    source("delay 65535cycles; MISO=Z;"),
    source("a[0]=42; let x=a[0]; b[1]=x; let y=b[1];", "buffer a[1]; buffer b[3];"),
    source(GUARD + "timeout 1ms; delay 1us;"),
    source("wait CS == LOW && SCK == LOW; spi.send(0x5a);"),
    source("data[0]=0x41; let byte=data[0]; uart.send(MISO,byte,6000000); "
           "custom.pulses(MISO,byte,8cycles,2cycles,5cycles);", "buffer data[1]; budget 182cycles;"),
    protocol(RECEIVE + "if rx!=a { a=rx; } else { b^=rx; } if rx==1 { b+=rx; } spi.send(b);", PINS + VARS),
    protocol("wait CS==LOW && SCK==LOW; abort when CS==HIGH; timeout 25us;" + RECEIVE +
             "match rx {0x43=>spi.send(0x99);default=>spi.send(rx);0x42=>spi.send(1);} wait CS==HIGH;",
             clock="12_000kHz"),
    "protocol Test {clock 24MHz; use uart.tx(pin=P3, baud=1000000);}",
    "protocol Test {clock 60MHz; use spi.responder(base=4,replies=0x01020304,default=0,timeout=1us);}",
    "protocol Test {clock 60MHz; use usb.nak(address=127,endpoint=15);}",
    "protocol Test {clock 60MHz; use custom.tx(coding=external,length=21,buffer=1000,msb=1);}",
    "protocol Test {clock 60MHz; use custom.pulse_tx(pin=P3,period=1us,zero_high=100ns,one_high=500ns);}",
])
def test_schedules(text, tmp_path):
    path = tmp_path / "schedule.pe"
    path.write_text(text)
    for optimize in (True, False):
        compare(path, tmp_path, optimize)


@pytest.mark.parametrize("text,reason", [
    *INVALID_PROTOCOLS,
    *((source(body, decl), reason) for decl, body, reason in INVALID_HARDWARE),
    *((f"protocol Test {{ clock 60MHz; use {call}; }}", reason) for call, reason in INVALID_PROFILES),
    (source("repeat 3 { if CS==LOW {delay 2cycles;} else {delay 4cycles;} }", "budget 23cycles;"),
     "cannot guarantee budget of 23"),
    (source("delay 1us;" * 256), "exceeds 256 rows"),
    (source("delay 1us;", "buffer x[2048];"), "overlap"),
    (source(RX + "spi.send(0);", "spi_clock 15MHz;"), "edge gap"),
    ("protocol Test {clock 48MHz; use usb.nak();}", "60 MHz"),
    ("protocol Test {clock 60MHz; var x=0; use uart.rx();}", "owns the channel"),
])
def test_rejection_preserves_output(text, reason, tmp_path):
    src, out = tmp_path / "broken.pe", tmp_path / "old.bin"
    src.write_text(text)
    out.write_bytes(b"old")
    result = subprocess.run([PEC, "compile", src, "-o", out], capture_output=True, text=True)
    assert result.returncode == 2
    assert "broken.pe:1:" in result.stderr and reason in result.stderr
    assert out.read_bytes() == b"old"


def test_cli_and_file_protection(tmp_path):
    src = tmp_path / "test.pe"
    text = (EXAMPLES_DIR / "spi_responder.pe").read_text()
    src.write_text(text)
    out = tmp_path / "out"
    subprocess.run([PEC, "compile", src, "-S", "--output", out], check=True)
    assert assemble(out.read_text()) == golden("spi_responder")
    result = subprocess.run([PEC, "compile", src, "-o", src], capture_output=True)
    assert result.returncode == 2 and src.read_text() == text
    src.write_text(protocol("\n  delay 1ns;"))
    result = subprocess.run([PEC, "compile", src], capture_output=True)
    assert b"test.pe:2:9:" in result.stderr
