# SPDX-License-Identifier: Apache-2.0
"""Check native profile expansion, resource reports and wire behavior."""
from pathlib import Path

import pytest

from pec import PROGRAMS, assemble, compile_protocol, golden
from tools.debugger import Image
from tools.simulator import Simulator

LIBRARY = Path(__file__).resolve().parents[1] / "examples" / "stdlib"


def build(call, clock="60MHz"):
    text = f"protocol Test {{ clock {clock};\n    use {call};\n}}"
    return compile_protocol(text, filename="test.pe")


@pytest.mark.parametrize("name", PROGRAMS)
def test_named_images(name):
    image = Image(LIBRARY / f"{name}.pe")
    assert image.data == golden(name)
    assert image.pins and all(line == 3 and "use " in row for line, _, row in image.listing)


@pytest.mark.parametrize("direction", ["tx", "rx"])
def test_raw_example(direction):
    image = Image(LIBRARY / f"raw_{direction}.pe")
    rows = ["link mode=nrzi period=12 sync=0x96 stuff=3", "crc width=8 taps=0x8c seed=0x5a"]
    if direction == "tx":
        rows.extend(["fill_packet address=512 length=4", "send_packet address=512 length=4"])
    else:
        rows.extend(["retry: receive_packet address=512 capacity=6",
                     "nop when=byte:0xff:0 miss=retry", "drain_packet address=512"])
    assert image.data == assemble([*rows, "halt"])
    assert all(line == 3 for line, _, _ in image.listing)


# Historical image checksums for non-default profile options.
PROFILE_VARIANTS = [
    ("uart.tx(baud=2400)",
     "26e198da693cb76d25a23074f0758df85c43f5c4885a69adc224247342f08c99"),
    ("uart.rx(baud=2400)",
     "ea56fcfb217a62b6a82bdaa1a3ebc96af91cc88203539ceb0669a907b984ab0f"),
    ("uart.tx(baud=9600)",
     "640d1d501f64be89447404e541ff8f4d392b21a97620012b5cbc893af2d2c4e2"),
    ("uart.rx(baud=9600)",
     "60621d6628face171b43d5998c6cfcd98197191918eaa15c0b12b02eaf79b5f5"),
    ("spi.controller(mode=1, half=5000cycles)",
     "664e876381531e7e24ef20b6ec5e9b6bbdc49bb65d0274c802f3a1855567ea70"),
    ("spi.controller(mode=2, half=65536cycles)",
     "ad932953e495ab4c3698ffb5a18f4a9ec023cca50df5c3dd1dd9ced2179058f4"),
    ("spi.query(mode=2, half=1us, sample_delay=350ns)",
     "4023177b40b96cd9960394f82810a8e0af2411eba9dbfac0d5c99ca2b6c7d58f"),
    ("spi.query(mode=3)",
     "a0d1fcc3209c74ee7063900db17aa20414b9539edd5e84cd347d02822ad12f9f"),
    ("i2c.write(address=0x16, rate=100kHz)",
     "606beec1a2f01c0a6c10e6f3aae12be831a461a3159ad44a9a4a83d75daf47b1"),
    ("usb.hid_button(vid=0x1234, product=0xabcd)",
     "c4f5349e0f410b3845dff9bc0d3e6f54d41222938f9594d8755009ad3b1789ec"),
    ("ethernet.tx(phy=manchester, length=123)",
     "258c9f93d203e18a939b50a776697d4f3dce6dce2b6d9ea4aad31dffbfc0d39f"),
    ("ethernet.match(local=0x112233445566)",
     "66c22fa2b64914bd8fd67309821d972d459c23c5d89f7a39416eb8d0d6d5916d"),
    ("ethernet.reply(remote=0x112233445566)",
     "47085816c781abcec5e14551de9338420ecb663d4892246bad1a0615a698c77a"),
]


def test_resources_and_cli():
    result = compile_protocol((LIBRARY / "usb_button.pe").read_text())
    assert "225/256 rows" in result.report and "Registers 2/4" in result.report
    assert "Scheduled channel" in result.report and "Normal loop" not in result.report
    assert assemble(result.assembly) == golden("usb_button")
    assert "Buffer frame SRAM [512, 2030)" in build("ethernet.rx()").report
    assert "Buffer frame SRAM [512, 532)" in build("ethernet.reply()").report
    assert "sum=R0" in build("spi.accumulator()").report
    responder = build("spi.responder(base=0x20, replies=0x01020304, default=0, timeout=20us)")
    assert "reply issue 3 clocks" in responder.report and "2 padding rows" in responder.report
    assert "byte:0xfc:0x20" in responder.assembly and "timeout=1200" in responder.assembly


def test_pin_and_clock_options():
    result = build("uart.tx(baud=1000000, pin=P3)", clock="24MHz")
    model = Simulator(assemble(result.assembly), tx=[0x41])
    assert model.step().oe == 8
    for bit in [0] + [(0x41 >> i) & 1 for i in range(8)] + [1]:
        for _ in range(24):
            model.step()
            assert (model.drive, model.oe) == (8 * bit, 8)
    pulses = build("custom.pulse_tx(pin=P2, period=1us, zero_high=100ns, one_high=500ns, bits=4, lsb=1)")
    assert "pin=P2 period=60 zero_high=6 one_high=30 bits=4 lsb=1" in pulses.assembly
    assert "byte:255" in build("usb.nak(address=127, endpoint=15)").assembly
    assert "byte:7:7" in build("usb.nak(address=127, endpoint=15)").assembly


def test_inline_timing_and_rx():
    source = """protocol Test {
        clock 60MHz;
        output TX=P2;
        output OUT=P3;
        buffer data[1];
        loop {
            data[0] = 0x41;
            let byte = data[0];
            uart.send(TX, byte, 6000000);
            custom.pulses(OUT, byte, 8cycles, 2cycles, 5cycles);
        }
    }"""
    for optimize in (True, False):
        result = compile_protocol(source, optimize=optimize)
        model = Simulator(assemble(result.assembly))
        assert "Normal loop 182 clocks" in result.report
        ticks = 182
        for i in range(ticks):
            model.step()
            assert (model.pc == 0) == (i == ticks - 1)
        assert result.assembly.count("copy") == 2
    with pytest.raises(ValueError, match="cannot guarantee budget"):
        compile_protocol(source.replace("loop {", "budget 181cycles; loop {"))


INVALID_PROFILES = [
    ("i2c.read(length=5)", "length"),
    ("i2c.read(register=256)", "register"),
    ("i2c.read(rate=200kHz)", "100 or 400"),
    ("i2c.target(address=128)", "7-bit"),
    ("i2c.target(initial=0x100000000)", "four bytes"),
    ("can.tx(id=0x800)", "11-bit"),
    ("can.tx(data=256,length=1)", "fitting length"),
    ("can.tx(length=9)", "0..8"),
    ("can.tx(rate=700kHz)", "whole clocks"),
    ("jtag.idcode(rate=7MHz)", "half period"),
    ("bad.name()", "unknown library profile"),
    ("uart.tx(baud=0)", "positive"),
    ("uart.tx(baud=10)", "clocks per bit"),
    ("uart.tx(baud=1, baud=2)", "duplicate option"),
    ("uart.rx(pin=P4)", "P0..P3"),
    ("uart.rx(bauds=9600)", "bauds"),
    ("spi.controller(mode=4)", "mode 0..3"),
    ("spi.query(mode=1, sample_delay=1cycles)", "CPHA"),
    ("spi.query(half=1ns)", "whole number"),
    ("spi.responder(base=1)", "aligned"),
    ("spi.accumulator(timeout=2ms)", "65535"),
    ("i2c.write(rate=1MHz)", "400 kHz"),
    ("i2c.write(address=128)", "7-bit"),
    ("usb.hid_button(product=0x10000)", "16-bit"),
    ("usb.nak(endpoint=16)", "4-bit"),
    ("ethernet.rx(buffer=16)", "overlaps instruction"),
    ("ethernet.tx(phy=usb)", "phy"),
    ("ethernet.match(local=0x1000000000000)", "48-bit"),
    ("ethernet.echo(buffer=531)", "crosses end"),
    ("custom.pulse_tx(period=21cycles)", "pulse widths"),
    ("custom.tx(coding=usb, length=1)", "coding"),
    ("custom.tx(capacity=4)", "requires length"),
    ("custom.tx(length=3, stuff=4)", "stuffing"),
    ("custom.tx(length=3, width=8, taps=4)", "polynomial"),
    ("custom.rx(capacity=5, width=3, taps=4)", "whole CRC"),
    ("custom.rx(capacity=6, coding=manchester, period=5cycles)", "line period"),
]


@pytest.mark.parametrize("call,reason", INVALID_PROFILES)
def test_diagnostics(call, reason):
    with pytest.raises(ValueError, match=reason) as exc:
        build(call)
    assert "test.pe:2:" in str(exc.value)


@pytest.mark.parametrize("profile", ["usb.nak()", "ethernet.echo()", "i2c.write()"])
def test_fixed_clock_and_channel_ownership(profile):
    with pytest.raises(ValueError, match="60 MHz"):
        build(profile, clock="48MHz")
    with pytest.raises(ValueError, match="owns the channel"):
        compile_protocol(f"protocol X {{ clock 60MHz; var x=0; use {profile}; }}")
    with pytest.raises(ValueError, match="expected '}'"):
        compile_protocol(f"protocol X {{ clock 60MHz; use {profile}; loop {{ delay 1us; }} }}")
