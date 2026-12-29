# SPDX-License-Identifier: Apache-2.0
import pytest

from pec import assemble, golden
from tools.host import Emulator


def test_encoding():
    assert assemble("""
        begin: nop when=pins:---1:---0 pins=z10- sample=msb:P3
        nop when=after:65536 hit=begin send=lsb:P0
    """) == bytes.fromhex("010011101e40d000 00012ffff0020000")


def test_watch_encoding_and_labels():
    assert assemble("""
        watch abort=1--- on_abort=abort timeout=65535 on_timeout=timeout
        restore R3 when=equal
        timeout: watch hit=0
        abort: cmp R2 when=!equal hit=1
    """) == bytes.fromhex("0103ffff08080f02 0201700010000b03 0000000000000f00 0103f00010000e02")


@pytest.mark.parametrize("row", [
    "watch abort=---- on_abort=0", "watch abort=---1", "watch on_abort=0",
    "watch timeout=-1 on_timeout=0", "watch timeout=65536 on_timeout=0",
    "watch timeout=1", "watch on_timeout=missing", "watch timeout=10 on_timeout=missing",
    "watch abort=---0 on_abort=2", "watch timeout=1 on_timeout=2",
    "nop when=after:0", "nop when=after:65537", "nop pins=---0 send=od:P0",
    "mark 2", "nop sample=msb:P4", "halt pins=---1", "load 256", "nop when=unknown",
    "nop pins=z0z", "nop when=equal:1", "nop hit=missing", "nop hit=2",
    "dispatch 1 hit=1", "dispatch 2 hit=0", "again: nop\nagain: nop",
    *(f"{op} R{n}" for op in ("save", "restore", "xor", "add", "cmp") for n in (-1, 4, 255)),
    "transfer clock=P0 tx=P0", "transfer rx=P1 clock=P1", "transfer tx=P2 select=P2",
    "transfer source=edge tx=P1", "transfer source=edge clock=P0 first=3",
    "transfer clock=P0 bits=9", "transfer clock=P0 bits=0", "transfer tx=P4",
    "transfer rx=P1 sample_delay=1", "transfer clock=P0 first=0",
    "transfer clock=P3 second=4097", "transfer tx=P1 release=1",
    "transfer rx=P1 finish_on_sample=1", "transfer rx=P1 open_drain=1",
    "transfer source=stretch mode=1 clock=P0 first=8 tx=P1", "transfer source=stretch clock=P0",
    "transfer", "transfer first=6 second=6 clock=P0 rx=P1 mode=1 sample_delay=1",
    "transfer first=6 second=6 clock=P0 rx=P1 sample_delay=6",
    "wait_level pin=P0 level=1 clocks=0", "wait_level pin=P4 level=1",
    "capture pin=P1 minimum=0", "capture pin=P0 minimum=65536",
    "pulses pin=P1 period=8 zero_high=8 one_high=3", "pulses pin=P2 period=500 zero_high=10 one_high=257",
    "link mode=usb period=39", "link mode=usb turnaround=79", "link mode=sni invert=1",
    "link mode=ethernet stuff=1", "link mode=manchester period=5", "link mode=nrz period=3",
    "link mode=nrzi stuff=8", "link mode=nrz collision=1", "crc width=33", "crc width=8 taps=0x12",
    "crc width=8 taps=0x8c seed=256", "receive_packet address=1500 capacity=549",
    "send_packet address=1024 length=1 pid=0x12", "store_packet address=2045 data=00000000",
    "store_packet address=100 data=616263", "drain_packet address=256 length=0",
    "fill_packet address=256 length=0", "read_packet address=2048", "packet_meta field=wrong",
])
def test_invalid_instruction(row):
    with pytest.raises(ValueError):
        assemble(row + "\nhalt")


def test_transfer_encoding():
    image = assemble("""
        transfer first=6 second=6 clock=P0 tx=P1 rx=P2 select=P3 hit=end
        capture pin=P0
        wait captured
        read_capture high_byte=1
        end: halt
    """)
    assert image[:32] == bytes.fromhex("04e0005005e31f70 0200000100005f06 0302700020000000 0400000000001f0b")


def test_packet_bounds_and_encoding():
    image = assemble("""
        store_packet address=2044 data=11223344
        drain_packet address=2044 length=4
        halt
    """)
    assert int.from_bytes(image[:8], "big") == (1 << 56) | (0x44332211 << 24) | (2044 << 13) | 0x1f7e
    with pytest.raises(ValueError, match="overlaps"):
        assemble("read_packet address=8\nhalt")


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


def test_wake_mask_commands():
    h = Emulator(None, None)
    calls = []
    h.command = lambda code, data=0: calls.append((code, data)) or (6 if code == 7 else 9)
    for channel, mask in [(2, 0), (0, -1), (0, 16), (1, 2.5)]:
        with pytest.raises(ValueError):
            h.set_wake_mask(channel, mask)
    assert not calls
    h.set_wake_mask(1, 9)
    assert calls == [(7, 15), (0, 1), (0, 5), (0, 10), (0, 2)]
    assert h.wake_mask(0) == 9
    assert calls[-3:] == [(7, 15), (0, 0), (0, 2)]
    with pytest.raises(RuntimeError, match="readback"):
        h.set_wake_mask(0, 0)
    calls.clear()
    h.command = lambda code, data=0: calls.append((code, data)) or 5
    with pytest.raises(RuntimeError, match="revision 6"):
        h.set_wake_mask(1, 15)
    with pytest.raises(RuntimeError, match="revision 6"):
        h.wake_mask(0)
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


def test_host_revision_and_capture():
    commands = []
    h = Emulator(None, None)
    def command(code, data=0):
        commands.append((code, data))
        return {15: 2, 4: 12, 5: 4, 6: 3, 7: 2, 8: 1}.get(data, 0)
    h.command = command
    with pytest.raises(RuntimeError, match="revision 3"):
        h.load(0, golden("spi_mode0"))
    assert commands == [(7, 15)]
    assert h.pulse_width(1) == (0x1234, True)


def test_revision_four_required_before_clear():
    h = Emulator(None, None)
    calls = []
    def command(code, data=0):
        calls.append((code, data))
        return 3
    h.command = command
    with pytest.raises(RuntimeError, match="revision 4"):
        h.load(0, golden("usb_button"))
    assert calls == [(7, 15)]
    replies = iter([2, 0, 14, 15, 13])
    h.command = lambda code, data=0: next(replies)
    assert h.packet_status(0) == (0, 1534, True)
