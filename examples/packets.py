# SPDX-License-Identifier: Apache-2.0
"""Revision 4 applications. Device policy and descriptor content live in SRAM."""
from tools.assembler import Program, pattern

ACK, NAK, STALL = 0xd2, 0x5a, 0x1e
IN, OUT, SETUP = 0x69, 0xe1, 0x2d
DATA0, DATA1 = 0xc3, 0x4b
BUFFER = 512


def packet_tx(length=60, *, mode="sni"):
    """Accept body bytes from the host. The MAC generates the framing."""
    p = Program()
    p.link(mode)
    p.fill_packet(BUFFER, length)
    p.send_packet(BUFFER, length)
    p.emit(op="halt")
    return p


def packet_rx(*, mode="sni"):
    """Publish one validated body, consume bad packets without publishing."""
    p = Program()
    p.link(mode)
    p.label("listen")
    p.receive_packet(BUFFER, 1518)
    p.emit("byte", 0xff00, miss="listen")
    p.drain_packet(BUFFER)
    p.emit(op="halt")
    return p


def ether_echo():
    """Raw Manchester, return a custom EtherType frame with swapped addresses."""
    p = Program()
    p.link("ethernet")
    p.label("listen")
    p.receive_packet(BUFFER, 1518)
    p.emit("byte", 0xff00, miss="listen")
    for i, v in enumerate((0x88, 0xb5)):
        p.read_packet(BUFFER+12+i)
        p.emit("byte", 0xff00 | v, miss="listen")
    for i in range(6):
        p.read_packet(BUFFER+i)
        p.emit(op="save", imm=0)
        p.read_packet(BUFFER+6+i)
        p.emit(op="copy")
        p.store_packet(BUFFER+i)
        p.emit(op="restore", imm=0)
        p.store_packet(BUFFER+6+i)
    p.emit("after", 576)
    p.send_packet(BUFFER, hit="listen")
    return p


def usb_reply():
    """Answer only a valid IN token for address zero, endpoint zero."""
    p = Program()
    p.link("usb")
    p.label("listen")
    p.receive_packet(BUFFER, 10)
    p.emit("byte", 0xff00, miss="listen")
    p.packet_meta("pid")
    p.emit("byte", 0xff00 | IN, miss="listen")
    p.read_packet(BUFFER)
    p.emit("byte", 0xff00, miss="listen")
    p.read_packet(BUFFER+1)
    p.emit("byte", 0x0700, miss="listen")
    p.send_packet(BUFFER, 0, pid=NAK, hit="listen")
    return p


# One button with seven constant padding bits. The sample identifiers are
# placeholders for simulation. Supply assigned IDs before deploying hardware.
REPORT = bytes.fromhex("05 01 09 05 a1 01 05 09 19 01 29 01 15 00 25 01 "
                       "75 01 95 01 81 02 75 07 95 01 81 03 c0")
CONFIGURATION = (bytes.fromhex("09 02 22 00 01 01 00 80 32 09 04 00 00 01 03 00 00 00 "
                              "09 21 11 01 00 01 22") + bytes([len(REPORT), 0]) +
                 bytes.fromhex("07 05 81 03 01 00 0a"))


def usb_button(vid=0xffff, product=1):
    """Low-speed HID example. P3 is a digital button, active high.

    EP0 implements the enumeration path for the descriptors below. EP1
    retains each report, including its DATA PID, until a host ACK.
    """
    dev = (bytes.fromhex("12 01 10 01 00 00 00 08") + vid.to_bytes(2, "little") +
           product.to_bytes(2, "little") + bytes.fromhex("00 01 00 00 00 01"))
    device, config, report = 1920, 1940, 1976
    zero, top, stage, enabled, sample, toggle = 2008, 2010, 2012, 2013, 2014, 2015
    frame, request = 2016, 2032
    p = Program()
    p.link("usb")

    def skip(value, dest):
        p.emit("byte", 0xff00 | value, hit=dest, miss=len(p.rows)+1)

    def load(value, dest=None):
        p.emit(op="load", imm=value, hit=dest)

    def send(pid, dest=None):
        p.send_packet(frame, 0, pid=pid, hit=dest)

    def listen(at):
        p.receive_packet(at, 10)
        p.emit("byte", 0xff00, miss="error")
        p.packet_meta("pid")

    for a, data in [(device, dev), (config, CONFIGURATION), (report, REPORT)]:
        for i in range(0, len(data), 4):
            p.store_packet(a+i, data[i:i+4].ljust(4, b"\0"))
    p.store_packet(zero, b"\0\0\x80\0")
    p.label("reset")
    p.store_packet(stage, bytes([0, 0, 0xff, DATA0]))
    p.read_packet(zero)
    p.emit(op="save", imm=0)
    p.read_packet(top)
    p.emit(op="save", imm=1, hit="listen")

    p.label("error")
    p.emit("byte", 0xff06, hit="reset", miss="listen")
    p.label("listen")
    listen(frame)
    p.label("classify")
    skip(IN, "address")
    skip(OUT, "address")
    p.emit("byte", 0xff00 | SETUP, miss="listen")
    p.label("address")
    p.read_packet(frame+1)
    p.emit("byte", 0x0700, miss="listen")
    p.read_packet(frame)
    p.emit(op="cmp", imm=0)
    p.emit("equal", hit="ep0", miss="other")
    p.label("other")
    p.emit(op="cmp", imm=1)
    p.emit("equal", hit="ep1", miss="listen")
    p.label("ep0")
    p.packet_meta("pid")
    skip(IN, "control_in")
    skip(OUT, "control_out")

    # A valid SETUP transaction supersedes any pending transfer.
    listen(request)
    p.emit("byte", 0xff00 | DATA0, miss="listen")
    p.packet_meta("length")
    p.emit("byte", 0xff08, miss="listen")
    send(ACK)
    p.read_packet(request+1)
    # Stage 0 stalls, 1 sends a status ZLP, 2 commits an address after ACK,
    # 3 commits a configuration after ACK. Other numbers select response data.
    for code, name in [(1, "getreport"), (6, "descriptor"), (5, "setaddr"), (9, "setconfig"),
                       (0, "getstatus"), (8, "getconfig"), (10, "getinterface")]:
        skip(code, name)
    p.emit(hit="unsupported")
    p.label("getreport")
    p.read_packet(request)
    p.emit("byte", 0xffa1, miss="unsupported")
    p.emit("pins", pattern("1---"), op="load", imm=1, hit="current", miss="unpressed")
    p.label("unpressed")
    load(0)
    p.label("current")
    p.store_packet(2044)
    load(23, "save")
    p.label("descriptor")
    p.read_packet(request)
    p.emit("byte", 0x8080, miss="unsupported")
    p.read_packet(request+3)
    for n, label in [(1, "device"), (2, "configuration"), (0x21, "hid")]:
        skip(n, label)
    p.emit("byte", 0xff22, hit="report", miss="unsupported")
    p.label("configuration")
    p.read_packet(request+6)
    skip(9, "config9")
    load(7, "save")
    p.label("getinterface")
    p.read_packet(request)
    # GET_INTERFACE and HID SET_IDLE share bRequest. Default polling only.
    skip(0x81, "interface")
    p.emit("byte", 0xff21, miss="unsupported")
    p.read_packet(request+3)
    p.emit("byte", 0xff00, hit="status", miss="unsupported")
    p.label("setaddr")
    p.read_packet(request)
    p.emit("byte", 0xff00, miss="unsupported")
    p.read_packet(request+3)
    p.emit("byte", 0xff00, miss="unsupported")
    p.read_packet(request+2)
    p.emit("byte", 0x8000, miss="unsupported")
    load(2, "save")
    p.label("setconfig")
    p.read_packet(request)
    p.emit("byte", 0xff00, miss="unsupported")
    p.read_packet(request+3)
    p.emit("byte", 0xff00, miss="unsupported")
    p.read_packet(request+2)
    p.emit("byte", 0xfe00, miss="unsupported")
    load(3, "save")
    for name, value in [("unsupported", 0), ("status", 1), ("device", 4),
                        ("report", 12), ("hid", 16), ("getstatus", 18),
                        ("getconfig", 19), ("config9", 20), ("interface", 22)]:
        p.label(name)
        load(value, "save")
    p.label("save")
    p.store_packet(stage, hit="listen")

    p.label("control_out")
    listen(frame)
    p.emit("byte", 0xff00 | DATA1, miss="listen")
    p.packet_meta("length")
    p.emit("byte", 0xff00, miss="listen")
    send(ACK, "unsupported")

    p.label("control_in")
    p.read_packet(stage)
    skip(0, "stall")
    # Select a packet by position within the control transfer. A retry
    # sees the same stage because only the ACK handler writes its successor.
    packets = [(1, zero, 0, DATA1, 0), (2, zero, 0, DATA1, 0), (3, zero, 0, DATA1, 0)]
    for first, address, n in [(4, device, len(dev)), (7, config, len(CONFIGURATION)),
                              (12, report, len(REPORT)), (16, config+18, 9),
                              (18, zero, 2), (19, enabled, 1), (20, config, 9), (22, zero, 1),
                              (23, 2044, 1)]:
        for i in range(0, n, 8):
            num = first+i//8
            packets.append((num, address+i, min(8, n-i), DATA0 if i & 8 else DATA1,
                            num+1 if i+8 < n else 0))
    for num, address, n, pid, successor in packets:
        p.emit("byte", 0xff00 | num, miss=len(p.rows)+3)
        load(successor)
        p.send_packet(address, n, pid=pid, hit="ep0_ack")
    p.label("stall")
    send(STALL, "listen")

    p.label("ep0_ack")
    listen(frame)
    p.emit("byte", 0xff00 | ACK, miss="classify")
    p.read_packet(stage)
    skip(2, "address_ack")
    p.emit("byte", 0xff03, hit="config_ack", miss="save")
    p.label("address_ack")
    p.read_packet(request+2)
    p.emit(op="save", imm=0)
    p.emit(op="save", imm=1)
    p.read_packet(top)
    p.emit(op="xor", imm=1, hit="save")
    p.label("config_ack")
    p.store_packet(stage, bytes([0, 0, 0xff, DATA0]))
    p.read_packet(request+2)
    p.emit(op="copy")
    p.store_packet(enabled, hit="listen")

    p.label("ep1")
    p.packet_meta("pid")
    p.emit("byte", 0xff00 | IN, miss="listen")
    p.read_packet(enabled)
    p.emit("byte", 0xff01, miss="nak")
    p.read_packet(sample)
    p.emit("byte", 0xffff, miss="report_in")
    p.emit("pins", pattern("1---"), op="load", imm=1, hit="cache", miss="low")
    p.label("low")
    load(0)
    p.label("cache")
    p.store_packet(sample)
    p.label("report_in")
    p.read_packet(toggle)
    p.emit(op="copy")
    p.send_packet(sample, 1, pid="tx")
    listen(frame)
    p.emit("byte", 0xff00 | ACK, miss="classify")
    load(0xff)
    p.store_packet(sample)
    p.read_packet(toggle)
    p.emit("byte", 0xff00 | DATA0, op="load", imm=DATA1, hit="flip", miss="data0")
    p.label("data0")
    load(DATA0)
    p.label("flip")
    p.store_packet(toggle, hit="listen")
    p.label("nak")
    send(NAK, "listen")
    return p


# Locally administered example addresses and experimental EtherType.
LOCAL = bytes.fromhex("02 00 00 00 00 01")
REMOTE = bytes.fromhex("02 00 00 00 00 02")


def sni_match(local=LOCAL, remote=REMOTE):
    """Run on lane 1. Match one known peer's request in a validated frame."""
    if len(local) != 6 or len(remote) != 6:
        raise ValueError("MAC addresses must be six bytes")
    p = Program()
    p.link("sni")
    p.label("listen")
    p.receive_packet(BUFFER, 1518)
    p.emit("byte", 0xff00, miss="listen")
    for offset, value in enumerate(local + remote + b"\x88\xb5PING"):
        p.read_packet(BUFFER+offset)
        p.emit("byte", 0xff00 | value, miss="listen")
    # A four-phase handshake lets both engines wait without pulse races.
    p.emit(op="mark", imm=1)
    p.emit("peer", op="mark", imm=0)
    p.emit("!peer", hit="listen")
    return p


def sni_reply(local=LOCAL, remote=REMOTE):
    """Run on lane 0. An independent external clock drives each direction."""
    if len(local) != 6 or len(remote) != 6:
        raise ValueError("MAC addresses must be six bytes")
    p = Program()
    p.link("sni")
    data = remote + local + b"\x88\xb5PONG"
    for i in range(0, len(data), 4):
        p.store_packet(BUFFER+i, data[i:i+4].ljust(4, b"\0"))
    p.label("ready")
    p.emit("peer", op="mark", imm=1)
    p.send_packet(BUFFER, len(data))
    p.emit("!peer", op="mark", imm=0, hit="ready")
    return p
