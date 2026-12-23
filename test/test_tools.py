# SPDX-License-Identifier: Apache-2.0
import pytest

from examples.programs import EXAMPLES, spi_controller
from tools.assembler import Program, pattern
from tools.host import Emulator


@pytest.mark.parametrize("name", EXAMPLES)
def test_images(name):
    p = EXAMPLES[name]()
    assert 1 <= len(p.rows) <= 256
    assert len(p.image()) == len(p.rows) * 8
    assert p.image()[:8] == p.words()[0].to_bytes(8, "big")


def test_encoding():
    p = Program()
    p.label("begin")
    p.emit("pins", pattern("---1", "---0"), pins="z10-", sample=("msb", 3))
    p.emit("after", 65536, hit="begin", send=("lsb", 0))
    assert p.words() == [0x010011101E40D000, 0x00012FFFF0020000]


def test_watch_encoding_and_labels():
    p = Program()
    p.watch(abort=pattern("1---"), on_abort="abort", timeout=65535, on_timeout="timeout")
    p.emit("equal", op="restore", imm=3)
    p.label("timeout")
    p.watch(hit=0)
    p.label("abort")
    p.emit("!equal", op="cmp", imm=2, hit=1)
    assert p.words() == [
        0x0103FFFF08080F02, 0x0201700010000B03,
        0x0000000000000F00, 0x0103F00010000E02,
    ]


@pytest.mark.parametrize("kwargs", [
    {"abort": 1, "on_abort": 0}, {"abort": 256}, {"on_abort": 0},
    {"timeout": -1, "on_timeout": 0}, {"timeout": 65536, "on_timeout": 0},
    {"timeout": 1}, {"on_timeout": "missing"}, {"timeout": 10, "on_timeout": "missing"},
    {"abort": 256, "on_abort": 1}, {"timeout": 1, "on_timeout": 1},
])
def test_invalid_watch(kwargs):
    p = Program()
    with pytest.raises(ValueError):
        p.watch(**kwargs, hit=0)
        p.words()


@pytest.mark.parametrize("op", ["save", "restore", "xor", "add", "cmp"])
def test_register_range(op):
    for index in (-1, 4, 255):
        with pytest.raises(ValueError):
            Program().emit(op=op, imm=index)


def test_sample_timing():
    for delay in (-1, 6, 7):
        with pytest.raises(ValueError):
            spi_controller(read_reply=True, sample_delay=delay)
    with pytest.raises(ValueError):
        spi_controller(mode=1, read_reply=True, sample_delay=1)
    with pytest.raises(ValueError):
        spi_controller(sample_delay=2)


@pytest.mark.parametrize("kwargs", [
    {"when": "after", "arg": 0}, {"when": "after", "arg": 65537},
    {"pins": "---0", "send": ("od", 0)}, {"op": "mark", "imm": 2},
    {"sample": ("msb", 4)}, {"op": "halt", "pins": "---1"},
    {"op": "load", "imm": 256}, {"when": "unknown"}, {"pins": "z0z"},
    {"when": "equal", "arg": 1}, {"op": "watch"},
])
def test_invalid_rows(kwargs):
    with pytest.raises(ValueError):
        Program().emit(**kwargs)


def test_targets():
    for op, hit, mask in [("nop", "missing", 0), ("nop", 2, 0),
                          ("dispatch", 1, 1), ("dispatch", 0, 2)]:
        p = Program()
        p.emit(op=op, imm=mask, hit=hit)
        p.emit(op="halt")
        with pytest.raises(ValueError):
            p.words()
    p = Program()
    p.label("again")
    with pytest.raises(ValueError):
        p.label("again")
    for _ in range(256):
        p.emit(hit="again")
    with pytest.raises(ValueError):
        p.emit(hit="again")


def test_invalid_image_does_not_clear_chip():
    writes = []
    h = Emulator(writes.append, lambda: 0)
    for n in (0, 7, 9, 2049, 2056):
        with pytest.raises(ValueError):
            h.load(0, bytes(n))
    with pytest.raises(ValueError):
        h.load(2, bytes(8))
    assert not writes


def test_fifo_route_commands():
    h = Emulator(None, None)
    calls = []

    def command(code, data=0):
        calls.append((code, data))
        return 5 if code == 7 else 2

    h.command = command
    with pytest.raises(ValueError):
        h.set_fifo_route(2)
    assert calls == []
    h.set_fifo_route(1)
    assert calls == [(7, 15), (0, 1), (1, 13)]
    assert h.fifo_routes() == 2
    h.set_fifo_route(0, False)
    assert calls[-3:] == [(7, 15), (0, 0), (1, 14)]

    calls.clear()
    h.command = lambda code, data=0: calls.append((code, data)) or 4
    with pytest.raises(RuntimeError, match="revision 5"):
        h.set_fifo_route(1)
    with pytest.raises(RuntimeError, match="revision 5"):
        h.fifo_routes()
    assert calls == [(7, 15), (7, 15)]


def test_busy_or_missing_hardware():
    writes = []
    h = Emulator(writes.append, lambda: 0, delay=lambda us: None, polls=2)
    with pytest.raises(RuntimeError, match="timeout"):
        h.start_both()
    assert writes == [0x13, 0x93]
    with pytest.raises(RuntimeError, match="Reset"):
        h.status(0)
    assert len(writes) == 2
    h = Emulator(writes.append, lambda: 0xC0, delay=lambda us: None)
    with pytest.raises(RuntimeError, match="rejected"):
        h.start_both()


@pytest.mark.parametrize("bad", [
    {"clock": 0, "tx": 0}, {"rx": 1, "clock": 1}, {"tx": 2, "select": 2},
    {"source": "edge", "tx": 1}, {"source": "edge", "clock": 0, "first": 3},
    {"clock": 0, "bits": 9}, {"clock": 0, "bits": 0}, {"tx": 4},
    {"rx": 1, "sample_delay": 1}, {"clock": 0, "first": 0},
    {"clock": 3, "second": 4097}, {"tx": 1, "release": True},
    {"rx": 1, "finish_on_sample": True}, {"rx": 1, "open_drain": True},
    {"source": "stretch", "mode": 1, "clock": 0, "first": 8, "tx": 1},
    {"source": "stretch", "clock": 0}, {},
])
def test_invalid_descriptor(bad):
    with pytest.raises(ValueError):
        Program().transfer(**bad)


def test_transfer_encoding():
    p = Program()
    p.transfer(6, 6, clock=0, tx=1, rx=2, select=3, hit="end")
    p.capture(0)
    p.emit("captured")
    p.read_capture(high_byte=True)
    p.label("end")
    p.emit(op="halt")
    words = p.words()
    assert words[0] == 0x04E0005005E31F70
    assert words[1] == 0x0200000100005F06
    assert words[2] == 0x0302700020000000
    assert words[3] == 0x0400000000001F0B
    assert all((words[i] >> 8) & 31 == 31 for i in (0, 1, 3))


def test_width_and_level_ranges():
    p = Program()
    for action in (lambda: p.wait_level(0, 1, 0), lambda: p.wait_level(4, 1),
                   lambda: p.capture(1, minimum=0), lambda: p.capture(0, minimum=65536),
                   lambda: p.pulses(1, 8, 8, 3), lambda: p.pulses(2, 500, 10, 257)):
        with pytest.raises(ValueError):
            action()
    assert p.rows == []


def test_host_revision_and_capture():
    commands = []
    h = Emulator(None, None)
    def command(code, data=0):
        commands.append((code, data))
        return {15: 2, 4: 12, 5: 4, 6: 3, 7: 2, 8: 1}.get(data, 0)
    h.command = command
    with pytest.raises(RuntimeError, match="revision 3"):
        h.load(0, EXAMPLES["spi_mode0"]().image())
    assert commands == [(7, 15)]
    assert h.pulse_width(1) == (0x1234, True)

@pytest.mark.parametrize("build", [
    lambda p: p.link("usb", period=39),
    lambda p: p.link("usb", turnaround=79),
    lambda p: p.link("sni", invert=True),
    lambda p: p.link("ethernet", stuff=1),
    lambda p: p.link("manchester", period=5),
    lambda p: p.link("nrz", period=3),
    lambda p: p.link("nrzi", stuff=8),
    lambda p: p.link("nrz", collision=True),
    lambda p: p.crc(33),
    lambda p: p.crc(8, 0x12),
    lambda p: p.crc(8, 0x8c, 256),
    lambda p: p.receive_packet(1500, 549),
    lambda p: p.send_packet(1024, 1, pid=0x12),
    lambda p: p.store_packet(2045, bytes(4)),
    lambda p: p.store_packet(100, b"abc"),
    lambda p: p.drain_packet(256, 0),
    lambda p: p.fill_packet(256, 0),
    lambda p: p.read_packet(2048),
    lambda p: p.packet_meta("wrong"),
])
def test_bad_packet_parameters(build):
    p = Program()
    with pytest.raises(ValueError):
        build(p)
    assert p.rows == []


def test_packet_bounds_and_encoding():
    p = Program()
    p.store_packet(2044, b"\x11\x22\x33\x44")
    p.drain_packet(2044, 4)
    p.emit(op="halt")
    assert p.words()[0] == (1 << 56) | (0x44332211 << 24) | (2044 << 13) | 0x1f7e
    p = Program()
    p.read_packet(8)
    p.emit(op="halt")
    with pytest.raises(ValueError, match="overlaps"):
        p.image()


def test_revision_four_required_before_clear():
    h = Emulator(None, None)
    calls = []
    def command(code, data=0):
        calls.append((code, data))
        return 3
    h.command = command
    with pytest.raises(RuntimeError, match="revision 4"):
        h.load(0, EXAMPLES["usb_button"]().image())
    assert calls == [(7, 15)]
    replies = iter([2, 0, 14, 15, 13])
    h.command = lambda code, data=0: next(replies)
    assert h.packet_status(0) == (0, 1534, True)
