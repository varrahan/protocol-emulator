# SPDX-License-Identifier: Apache-2.0
"""Black-box wire, SRAM, watchdog and host checks for revision 4."""
from zlib import crc32

import cocotb
from test import Board, library_example
from pec import assemble
from sni_clocks import PROFILES, sni_pulses

# Independent on-wire expectations for the USB and Ethernet profiles.
ACK, NAK, STALL = 0xd2, 0x5a, 0x1e
IN, OUT, SETUP = 0x69, 0xe1, 0x2d
DATA0, DATA1 = 0xc3, 0x4b
REPORT = bytes.fromhex("05 01 09 05 a1 01 05 09 19 01 29 01 15 00 25 01 "
                       "75 01 95 01 81 02 75 07 95 01 81 03 c0")
CONFIGURATION = (bytes.fromhex("09 02 22 00 01 01 00 80 32 09 04 00 00 01 03 00 00 00 "
                              "09 21 11 01 00 01 22") + bytes([len(REPORT), 0]) +
                 bytes.fromhex("07 05 81 03 01 00 0a"))
LOCAL = bytes.fromhex("02 00 00 00 00 01")
REMOTE = bytes.fromhex("02 00 00 00 00 02")


def bits(data):
    return [(v >> i) & 1 for v in data for i in range(8)]


def check_usb(payload, width):
    # Independent MSB-first polynomial division in serial arrival order.
    reg = mask = (1 << width)-1
    for b in payload:
        top = (reg >> (width-1)) ^ b
        reg = ((reg << 1) & mask) ^ ((5 if width == 5 else 0x8005) if top else 0)
    return [int(c) for c in format(reg ^ mask, f"0{width}b")]


def usb(pid, data=b"", *, corrupt=False, omit_stuff=False):
    packet = bits([0x80, pid])
    if pid & 3 != 2:
        raw = bits(data)
        if pid & 3 == 1:
            raw = raw[:11]
        packet += raw + check_usb(raw, 5 if pid & 3 == 1 else 16)
        if corrupt:
            packet[-1] ^= 1
    seq, level, ones = [], 2, 0
    for bit in packet:
        if not bit:
            level ^= 3
        seq.append(level)
        ones = ones+1 if bit else 0
        if ones == 6 and not omit_stuff:
            ones = 0
            level ^= 3
            seq.append(level)
    return seq+[0, 0, 2]


def token(addr, ep=0):
    return (addr | (ep << 7)).to_bytes(2, "little")


def ethernet(body):
    body = body.ljust(60, b"\0")
    return b"\x55"*7 + b"\xd5" + body + crc32(body).to_bytes(4, "little")


def manchester(packet):
    return [half for b in bits(packet) for half in (3-b, 2+b)]


def literal(p, address, data):
    for i in range(0, len(data), 4):
        chunk = data[i:i+4].ljust(4, b"\0")
        p.append(f"store_packet address={address + i} data={chunk.hex()}")


async def status(b):
    s = await b.command(1, 9)
    n = await b.command(1, 10) | ((await b.command(1, 11)) << 4)
    m = await b.command(1, 12)
    return s, n | ((m & 7) << 8), bool(m & 8)


async def start(b, p, wait=16):
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles(wait)


async def check_done(b, limit=100, fault=False):
    await b.until(lambda: not b.host & 16, limit=limit)
    assert (await b.command(7)) & 12 == (8 if fault else 4)
    assert b.oe == 0


async def emit_usb(b, seq, offset=0):
    # Alternating single-clock perturbations plus cumulative frequency error.
    position = 0
    for i, symbol in enumerate(seq):
        b.dut.uio_in.value = symbol
        to = round((i+1)*40/(1+offset)) + (i % 3-1 if offset else 0)
        await b.cycles(to-position)
        position = to


async def expect_wave(b, seq, clocks, mask, bias=0, timeout=300):
    await b.until(lambda: b.oe != 0, timeout)
    for i, symbol in enumerate(seq):
        for j in range(clocks):
            assert (b.oe, b.out) == (mask, symbol | bias), (i, j, b.oe, b.out, symbol)
            await b.cycles()
    assert not b.oe


@cocotb.test()
async def usb_transmitter(dut):
    b = Board(dut)
    await b.reset(2)
    for pid, payload in [(0xd2, b""), (0x69, token(127, 15)), (0x2d, token(0)),
                         (0xc3, b""), (0x4b, bytes.fromhex("ff ff 00 7e 55 f8 1f ff"))]:
        p = ["link mode=usb"]
        literal(p, 1900, payload)
        p.append(f"send_packet address=1900 length={len(payload)} pid={pid}")
        p.append("halt")
        await start(b, p, 0)
        await expect_wave(b, usb(pid, payload), 40, 7, 4)
        await check_done(b)


@cocotb.test()
async def usb_receiver(dut):
    b = Board(dut)
    await b.reset(2)
    data = b"\xff"*8
    cases = [(usb(0xc3, data), data, -0.015, 0), (usb(0xc3, data), data, 0.015, 0),
             (usb(0xd2), b"", 0, 0), (usb(0x4b), b"", 0, 0),
             (usb(0xc3, data, corrupt=True), b"", 0, 2),
             (usb(0xc3, data, omit_stuff=True), b"", 0, None),
             (usb(0x69, token(4, 2), corrupt=True), b"", 0, 2),
             (usb(0x12), b"", 0, 1), ([0, 0, 2], b"", 0, 7),
             ([0]*8+[2], b"", 0, 6)]
    p = [
        "link mode=usb",
        "receive_packet address=2000 capacity=10",
        "nop when=byte:0xff:0 miss=end",
        "drain_packet address=2000",
        "end: halt",
    ]
    for seq, want, offset, code in cases:
        await start(b, p)
        await emit_usb(b, seq, offset)
        await check_done(b)
        result, n, busy = await status(b)
        assert not busy and (result == code if code is not None else result != 0), (seq, result, code)
        assert n == len(want) and await b.command(7, 13) == len(want)
        assert bytes([await b.receive() for _ in want]) == want


@cocotb.test()
async def memory_and_fifo(dut):
    b = Board(dut)
    await b.reset()
    p = [
        "fill_packet address=2011 length=37",
        "load 153",
        "store_packet address=2024",
        "read_packet address=2024",
        "push",
        "drain_packet address=2011 length=37",
        "halt",
    ]
    await start(b, p, 40)
    src = bytearray(range(37))
    for v in src:
        await b.enqueue(v)
    await b.cycles(85)
    assert await b.command(7, 13) == 8
    assert await b.receive() == 0x99
    src[13] = 0x99
    assert bytes([await b.receive() for _ in src]) == src
    await check_done(b)
    # Bypass the assembler to verify hardware bounds protection.
    for base in [0, 2046]:
        p = [
            "store_packet address=1024 data=74657374",
            "halt",
        ]
        image = assemble(p)
        word = int.from_bytes(image[:8], "big") ^ ((1024 ^ base) << 13)
        await start(b, word.to_bytes(8, "big") + image[8:])
        await check_done(b, fault=True)

    # A valid buffer with an illegal resume PC must fault at issue. In
    # particular, a FILL must never enter its wait-for-TX state here.
    p = [
        "fill_packet address=2000 length=4",
        "halt",
    ]
    image = bytearray(assemble(p))
    image[0] = 2  # Only PCs 0 and 1 exist.
    await start(b, bytes(image))
    await check_done(b, fault=True)
    assert await status(b) == (0, 0, False)


@cocotb.test()
async def ethernet_manchester(dut):
    b = Board(dut)
    await b.reset()
    for src in (b"\xff"*6 + b"\x02\x00\x00\x00\x00\x01\x88\xb5", bytes(range(72))):
        p = ["link mode=ethernet"]
        literal(p, 1800, src)
        p.append(f"send_packet address=1800 length={len(src)}")
        p.append("halt")
        await start(b, p, 0)
        await expect_wave(b, manchester(ethernet(src)), 3, 3, timeout=350)
        await b.cycles(575)
        assert b.host & 16
        await check_done(b)
    p = [
        "link mode=ethernet",
        "receive_packet address=1800 capacity=100",
        "nop when=byte:0xff:0 miss=done",
        "send_packet address=1800",
        "done: halt",
    ]
    for broken in (False, True):
        await start(b, p)
        wire = manchester(ethernet(src))
        if broken:
            wire[-30] ^= 1
            wire[-29] ^= 1
        for v in wire:
            dut.uio_in.value = v
            await b.cycles(3)
        dut.uio_in.value = 0
        if not broken:
            await expect_wave(b, wire, 3, 3)
        await check_done(b, limit=600)
        assert await status(b) == ((2, 0, False) if broken else (0, len(src), False))


@cocotb.test()
async def cancel_packet(dut):
    b = Board(dut)
    await b.reset(2)
    p = [
        "link mode=usb",
        "watch timeout=160 on_timeout=end",
        "send_packet address=1400 length=0 pid=0xd2",
        "end: halt",
    ]
    await start(b, p, 40)
    assert b.oe == 7
    await check_done(b, 165)
    assert await b.command(7, 14) == 2
    await b.command(1, 1)
    await b.cycles(80)
    assert b.oe == 7
    await b.command(1, 2)
    assert not b.oe
    await b.command(1, 1)
    await b.cycles(80)
    dut.ena.value = 0
    await b.cycles()
    assert not b.oe and not b.host

def raw_wire(mode, data):
    # Reflected 8-bit CRC. Independent shift register with feedback bit 7.
    crc = 0x5a
    for bit in bits(data):
        crc = (crc >> 1) ^ (0x8c if (crc ^ bit) & 1 else 0)
    frame = b"\x96"+data+bytes([crc])
    if mode == "manchester":
        return manchester(frame)
    if mode == "nrz":
        return [2+bit for bit in bits(frame)]
    seq, ones, level = [], 0, 2
    for bit in bits(frame):
        if not bit:
            level ^= 1
        seq.append(level)
        ones = ones+1 if bit else 0
        if ones == 3:
            level ^= 1
            seq.append(level)
            ones = 0
    return seq


@cocotb.test()
async def programmable_coding(dut):
    """Use identical machinery without USB or Ethernet framing."""
    b = Board(dut)
    await b.reset()
    data = b"\x01\xff\x27\x6b"
    for mode, period in [("nrz", 5), ("manchester", 10), ("nrzi", 12)]:
        p = [
            f"link mode={mode} period={period} sync=0x96 stuff={3 if mode == 'nrzi' else 0}",
            "crc width=8 taps=0x8c seed=0x5a",
        ]
        literal(p, 1407, data)
        p.append("send_packet address=1407 length=4")
        p.append("receive_packet address=2000 capacity=6")
        p.append("nop when=byte:0xff:0 miss=done")
        p.append("drain_packet address=2000")
        p.append("done:")
        p.append("halt")
        await start(b, p, 0)
        seq = raw_wire(mode, data)
        duration = period//2 if mode == "manchester" else period
        await expect_wave(b, seq, duration, 3)
        await b.cycles(22)
        for s in seq:
            dut.uio_in.value = s
            await b.cycles(duration)
        dut.uio_in.value = 0
        await check_done(b)
        assert await status(b) == (0, 4, False), mode
        assert bytes([await b.receive() for _ in data]) == data


async def sni_frame(b, tx, rx, high, delay, tx_offset):
    from cocotb.triggers import Timer
    # Separate PHY clock phases. RX clock samples the center of its data.
    step = 100_000
    txbits, rxbits = bits(tx), bits(rx)
    events = {}
    def add(t, callback):
        events.setdefault(t, []).append(callback)
    for n in range(max(len(txbits), len(rxbits))+100):
        t = step*(n+1)
        if n <= len(rxbits):
            add(t, ("rxclk", 1))
            add(t+50000, ("rxclk", 0))
            add(t-40000, ("rx", 4 | (rxbits[n]<<1) if n < len(rxbits) else 0))
        add(t+tx_offset, ("txclk", 1))
        add(t+tx_offset+high, ("txclk", 0))
        if n <= len(txbits)+1:
            want = 4 | (txbits[n-1]<<1) if 1 <= n <= len(txbits) else 0
            add(t+tx_offset-24700, ("check", want))
            add(t+tx_offset, ("check", want))
    signals = dict(txclk=0, rxclk=0, rx=0)
    instant = 0
    await Timer(delay, unit="ps")
    for t, actions in sorted(events.items()):
        await Timer(t-instant, unit="ps")
        instant = t
        for key, value in actions:
            if key=="check":
                assert b.out==value and b.oe==(6 if value else 0), (t,b.out,b.oe,value)
            else:
                signals[key] = value
        b.dut.uio_in.value = ((signals["rx"] | signals["rxclk"])<<4) | signals["txclk"]
    b.dut.uio_in.value = 0


@cocotb.test()
async def serial_phy(dut):
    b = Board(dut)
    await b.reset()
    tx = b"\xff"*6 + bytes.fromhex("02 00 00 00 00 01 88 b5")
    rx = bytes(range(60))
    p = ["link mode=sni"]
    literal(p, 1600, tx)
    p.append(f"send_packet address=1600 length={len(tx)}")
    p.append("halt")
    q = [
        "link mode=sni",
        "receive_packet address=400 capacity=1518",
        "nop when=byte:0xff:0 miss=discard",
        "drain_packet address=400",
        "discard: halt",
    ]
    await b.load(0,p)
    await b.load(1,q)
    for high,offset,broken in [(20000,5400,False),(30000,30000,True)]:
        await b.command(1,3)
        await b.cycles(70)
        incoming = bytearray(ethernet(rx))
        if broken:
            incoming[-1] ^= 1
        await sni_frame(b, ethernet(tx), incoming, high, 3140, offset)
        if not broken:
            assert await b.command(7,13)==8
            assert bytes([await b.receive() for _ in rx]) == rx
        await b.until(lambda: not b.host & 48, 40)
        assert await status(b) == ((2, 0, False) if broken else (0,60,False))
        assert await b.command(7,13)==0
        assert await b.command(7) & 12 == 4
        await b.command(0,0)
        assert await b.command(7) & 12 == 4
        await b.command(0,1)


@cocotb.test()
async def library_usb_nak(dut):
    """Ignore other tokens and corrupt CRCs, then respond to a valid EP0 IN."""
    b = Board(dut)
    await b.reset(2)
    await start(b, library_example("usb_nak"))
    for seq in (usb(0x69, token(0), corrupt=True), usb(0x69, token(1)),
                usb(0x69, token(0, 2)), usb(0xe1, token(0))):
        await emit_usb(b, seq)
        for _ in range(250):
            await b.cycles()
            assert not b.oe
    await emit_usb(b, usb(0x69, token(0)))
    await expect_wave(b, usb(0x5a), 40, 7, 4)
    assert b.host & 16


@cocotb.test()
async def library_packet_streams(dut):
    """Run FIFO-backed library images and check wire bits against independent encoders."""
    b = Board(dut)
    await b.reset()
    body = bytes(range(60))
    await start(b, library_example("sni_tx"))
    for value in body:
        await b.enqueue(value)
    await b.cycles(70)
    await sni_frame(b, ethernet(body), b"", 20000, 3140, 5400)
    await check_done(b)

    raw = b"\x01\xff\x27\x6b"
    for mode, data, seq, clocks in [
        ("manchester", body, manchester(ethernet(body)), 3),
        ("raw", raw, raw_wire("nrzi", raw), 12),
    ]:
        await start(b, library_example(mode + "_tx"))
        for value in data:
            await b.enqueue(value)
        await expect_wave(b, seq, clocks, 3, timeout=350)
        await check_done(b, limit=600)
        await start(b, library_example(mode + "_rx"), 40)
        for symbol in seq:
            dut.uio_in.value = symbol
            await b.cycles(clocks)
        dut.uio_in.value = 0
        await b.cycles(85)
        assert (await status(b))[:2] == (0, len(data))
        assert bytes([await b.receive() for _ in data]) == data
        await check_done(b)


@cocotb.test()
async def hid_transactions(dut):
    """Exercise low-speed enumeration, retransmits, toggles, filtering and reset."""
    b = Board(dut)
    await b.reset(2)
    await start(b, library_example("usb_button"), 235)
    addr = button = 0

    async def host(pid, payload=b"", *, corrupt=False):
        for symbol in usb(pid, payload, corrupt=corrupt):
            dut.uio_in.value = symbol | button
            await b.cycles(40)
            assert b.oe==0, ("early drive", pid, b.out, b.host)

    async def gap():
        await b.cycles(53)

    async def expect(pid, payload=b""):
        await expect_wave(b, usb(pid, payload), 40, 7, 4, timeout=205)
        await gap()

    async def setup(payload):
        await host(SETUP, token(addr))
        await gap()
        await host(DATA0, bytes.fromhex(payload))
        await expect(ACK)

    async def read(descriptor):
        for i in range(0, len(descriptor), 8):
            await host(IN, token(addr))
            await expect(DATA1 if not i&8 else DATA0, descriptor[i:i+8])
            await host(ACK)
            await gap()
        await host(OUT, token(addr))
        await gap()
        await host(DATA1)
        await expect(ACK)

    async def commit():
        await host(IN, token(addr))
        await expect(DATA1)
        await host(ACK)
        await gap()

    await host(IN, token(0), corrupt=True)
    await b.cycles(300)
    assert b.oe==0
    await host(IN, token(addr, 1))
    await expect(NAK)
    await setup("80 06 00 01 00 00 12 00")
    await read(bytes.fromhex("12 01 10 01 00 00 00 08 ff ff 01 00 00 01 00 00 00 01"))
    await setup("00 05 0b 00 00 00 00 00")
    # The address cannot change before the ACK of the status stage.
    await host(IN, token(addr))
    await expect(DATA1)
    await commit()
    addr = 11
    await host(IN, token(0))
    await b.cycles(300)
    assert b.oe==0
    await setup("80 06 00 02 00 00 09 00")
    await read(CONFIGURATION[:9])
    await setup("80 06 00 02 00 00 22 00")
    await read(CONFIGURATION)
    await setup("00 09 01 00 00 00 00 00")
    await commit()
    await setup("81 06 00 22 00 00 1d 00")
    await read(REPORT)
    await setup("a1 01 00 01 00 00 01 00")
    await read(b"\x00")
    await setup("21 0a 00 00 00 00 00 00")
    await commit()
    await setup("80 fe 00 00 00 00 01 00")
    await host(IN, token(addr))
    await expect(STALL)
    for value, pid, report, ack in [(8, DATA0, 1, False), (0, DATA0, 1, True),
                                     (0, DATA1, 0, True)]:
        button = value
        await host(IN, token(addr,1))
        await expect(pid, bytes([report]))
        if ack:
            await host(ACK)
            await gap()
    dut.uio_in.value = 0
    await b.cycles(200)
    dut.uio_in.value = 2
    await b.cycles(100)
    await host(IN, token(0,1))
    await expect(NAK)
    await b.command(1,2)
    assert not b.oe


@cocotb.test()
async def echo_and_filter(dut):
    b = Board(dut)
    await b.reset()
    await start(b, library_example("ether_echo"))
    header = bytes.fromhex("02 10 16 22 33 44 02 00 00 00 00 01")
    for etype in (b"\x08\x00", b"\x88\xb5"):
        data = header + etype + bytes(range(52))
        for v in manchester(ethernet(data)):
            dut.uio_in.value=v
            await b.cycles(3)
        dut.uio_in.value=0
        await b.cycles(600)
        assert not b.oe
    expected = header[6:] + header[:6] + data[12:]
    await expect_wave(b, manchester(ethernet(expected)), 3, 3, timeout=450)
    await b.command(1, 2)
    assert b.oe==0


@cocotb.test()
async def packet_boundary_conditions(dut):
    """No unvalidated drain, no output on starvation, partial-byte guard."""
    b = Board(dut)
    await b.reset(2)
    p = [
        "link mode=usb",
        "receive_packet address=2040 capacity=8",
        "drain_packet address=2040",
        "halt",
    ]
    await start(b, p)
    await emit_usb(b, usb(0xc3, bytes(range(8))))
    await check_done(b, fault=True)
    assert await status(b) == (3,0,False)
    assert await b.command(7,13) == 0

    # Undefined opcode, unvalidated replay and unvalidated publish.
    for image in (bytes.fromhex("0100000000001fce 0101000000000800"),
                  assemble("send_packet address=1024\nhalt"),
                  assemble("drain_packet address=1024\nhalt")):
        await start(b, image)
        await check_done(b, fault=True)

    p = [
        "watch timeout=80 on_timeout=end",
        "fill_packet address=200 length=40",
        "end: halt",
    ]
    await start(b,p)
    await b.enqueue(0x87)
    await check_done(b)
    assert await b.command(7,14)==2
    p = ["link mode=sni collision=1"]
    literal(p, 100, b"test")
    p.append("send_packet address=100 length=4")
    p.append("halt")
    await start(b,p,35)
    dut.uio_in.value = 8
    await check_done(b)
    assert await status(b)==(8,0,False)


@cocotb.test()
async def long_sni_receive(dut):
    """1518-byte untagged frame, shifted SFD and a slow host draining the tail."""
    b = Board(dut)
    await b.reset()
    await start(b, library_example("sni_rx"))
    src = bytes(((i*49+23) ^ (i>>6)) & 255 for i in range(1514))
    for bit in [1,0,1]+bits(ethernet(src)):
        dut.uio_in.value = 4 | (bit<<1)
        await b.cycles(3)
        dut.uio_in.value = 5 | (bit<<1)
        await b.cycles(3)
    dut.uio_in.value = 0
    await b.cycles(100)
    assert await status(b)==(0,len(src),True)
    assert bytes([await b.receive() for _ in src])==src
    await check_done(b)


@cocotb.test()
async def inverted_raw_and_independent_lanes(dut):
    b = Board(dut)
    await b.reset(2)
    a = [
        "link mode=usb",
        "send_packet address=256 length=0 pid=0xd2",
        "halt",
    ]
    c = [
        "link mode=nrz period=4 msb=1 invert=1",
        "store_packet address=256 data=35f71298",
        "send_packet address=256 length=4",
        "halt",
    ]
    await b.load(0,a)
    await b.load(1,c)
    await b.command(1,3)
    u = [s|4 for s in usb(0xd2) for _ in range(40)]
    r = [3-((v>>i)&1) for v in (0x35,0xf7,0x12,0x98) for i in reversed(range(8)) for _ in range(4)]
    pos=[0,0]
    for _ in range(840):
        for lane,seq,mask in [(0,u,7),(1,r,3)]:
            oe = b.oe>>(4*lane) & 15
            if oe:
                assert oe==mask and seq[pos[lane]]==b.out>>(4*lane) & 15
                pos[lane]+=1
            else:
                assert pos[lane] in (0,len(seq))
        await b.cycles()
    assert pos==[len(u),len(r)]
    assert not b.oe and not b.host & 0x30


@cocotb.test()
async def autonomous_phy_response(dut):
    b = Board(dut)
    await b.reset()
    await b.load(0, library_example("sni_reply"))
    await b.load(1, library_example("sni_match"))
    await b.command(1, 3)
    await b.cycles(100)
    # The chip handles the complete exchange without any host command.
    # TX clock rises two core cycles after the recovered RX clock.
    async def cycle(rx):
        dut.uio_in.value = rx << 4
        await b.cycles(2)
        dut.uio_in.value = (rx | 1) << 4
        await b.cycles(2)
        value = (b.out, b.oe)
        dut.uio_in.value = (rx << 4) | 1
        await b.cycles(2)
        return value

    for payload in (b"DROP", b"PING", b"PING"):
        for bit in bits(ethernet(LOCAL + REMOTE + b"\x88\xb5" + payload)):
            assert await cycle(4 | (bit << 1)) == (0,0)
        reply = []
        for _ in range(730):
            out, oe = await cycle(0)
            if oe:
                assert oe == 6 and out & 4
                reply.append((out >> 1) & 1)
        expected = bits(ethernet(REMOTE + LOCAL + b"\x88\xb5PONG")) if payload==b"PING" else []
        assert reply == expected
    assert b.host & 0x30 == 0x30


@cocotb.test()
async def jittered_phy_response(dut):
    """Replay a subset of the asynchronous RX/TX phase sweep at 1 ps resolution."""
    import os
    from cocotb.triggers import ReadOnly, Timer, ValueChange
    from cocotb.utils import get_sim_time

    round_trip_ps = int(os.environ.get("SNI_PAD_ROUND_TRIP_PS", "10000"))
    assert round_trip_ps >= 0
    pad_in_ps = round_trip_ps // 2
    pad_out_ps = round_trip_ps - pad_in_ps
    late = []
    last_change_fs = 0
    delta_events = 0

    # Count actual pulses too. Both edge samples can miss a short glitch
    # when control passes from the local pin registers to the packet engine.
    activations = [0, 0, 0]

    async def track_changes(signal, pins):
        nonlocal last_change_fs, delta_events
        previous = signal.value
        while True:
            await ValueChange(signal)
            # A zero-delay gate can toggle and recover in one simulator
            # time step. Record every transition that lasts for physical time.
            await ReadOnly()
            current = signal.value
            if current != previous:
                last_change_fs = get_sim_time(unit="fs")
                if previous.is_resolvable and current.is_resolvable:
                    rising = int(current) & ~int(previous)
                    for index, mask in pins:
                        activations[index] += bool(rising & mask)
                previous = current
            else:
                delta_events += 1

    b = Board(dut)
    await b.reset()
    cocotb.start_soon(track_changes(dut.uio_out, [(0, 4)]))
    cocotb.start_soon(track_changes(dut.uio_oe, [(1, 2), (2, 4)]))
    await b.load(0, library_example("sni_reply"))
    await b.load(1, library_example("sni_match"))
    await b.command(1, 3)
    await b.cycles(100)
    pong = bits(ethernet(REMOTE + LOCAL + b"\x88\xb5PONG"))
    # Case, frequency profile, initial delays (ps), RX/TX high targets (ns).
    # Include all nine pulse-width pairs, a corrupt FCS and an unrelated packet.
    for case, mode, rp, tp, rh, th in (
        (0,   0,     0,     0, 35, 20),
        (10,  4,  2761, 71433, 35, 20),
        (17,  5,  5020, 19176, 35, 20),
        (43,  1, 11546, 23192, 35, 20),
        (76,  4,   211,   211, 35, 20),
        (77,  5,   211,   211, 35, 20),
        (78,  1,     0,     0, 35, 25),
        (186, 2,  6275, 81222, 35, 30),
        (234, 3,     0,     0, 50, 20),
        (324, 4,  3765, 42870, 50, 25),
        (379, 5, 14056, 14558, 50, 25),
        (402, 5,  3012,  9789, 50, 30),
        (469, 1,   211, 19176, 65, 20),
        (573, 4,  7530, 22941, 65, 25),
        (683, 1, 14809, 39858, 65, 30),
    ):
        payload = b"DROP" if case == 77 else b"PING"
        frame = bits(ethernet(LOCAL + REMOTE + b"\x88\xb5" + payload))
        if case == 76:
            frame[-1] ^= 1
        expected = [] if case in (76, 77) else pong
        events = {}

        def add(fs, action, value=0):
            # External inputs reach the die later. To observe the PHY end of
            # the return path at time t, sample the die at t - output delay.
            shift = -pad_out_ps if action in ("setup", "sample") else pad_in_ps
            events.setdefault((fs + 500) // 1000 + shift, []).append((action, value))

        rx, tx = (108329 + rp) * 1000, (108329 + tp) * 1000
        data_at = rx - (90 - rh) * 1_000_000
        pulses = sni_pulses(261224000 + 2 * case, PROFILES[mode], rh * 1_000_000)
        for n, (rx_period, tx_period, high) in enumerate(pulses):
            if n <= len(frame):
                add(data_at, "data", 4 | frame[n] << 1 if n < len(frame) else 0)
            add(rx, "rx", 1)
            add(rx + high, "rx")
            data_at = rx + high + 10_000_000
            add(tx - 24_700_000, "setup")
            add(tx, "sample", n)
            add(tx, "tx", 1)
            add(tx + th * 1_000_000, "tx")
            rx += rx_period
            tx += tx_period

        signals = dict(data=0, rx=0, tx=0)
        instant = count = 0
        await b.cycles(2)
        before = activations.copy()
        for t, actions in sorted(events.items()):
            await Timer(t - instant, unit="ps")
            instant = t
            for action, value in actions:
                if action == "setup":
                    setup = b.out, b.oe
                    continue
                if action == "sample":
                    pins = b.out, b.oe
                    stable_fs = get_sim_time(unit="fs") - last_change_fs
                    if setup != pins or stable_fs < 24_700_000:
                        late.append((case, value, stable_fs))
                    if b.oe:
                        assert count < len(expected), (case, t, "extra TX bit")
                        assert pins == (4 | expected[count] << 1, 6), (case, t, count)
                        count += 1
                    else:
                        assert b.out == 0 and count in (0, len(expected)), (case, t, count)
                    continue
                signals[action] = value
            dut.uio_in.value = ((signals["data"] | signals["rx"]) << 4) | signals["tx"]
        assert count == len(expected), (case, count)
        pulses_seen = [end - start for start, end in zip(before, activations)]
        assert pulses_seen == [int(bool(expected))] * 3, (case, "TX enable pulses", pulses_seen)
        assert b.host & 0x30 == 0x30
    dut._log.info("All SNI edge data, FCS and rejection checks passed with %d ps round trip", round_trip_ps)
    if delta_events:
        dut._log.info("%d output events settled back to the same value within one simulator step", delta_events)
    if late:
        case, edge, stable_fs = min(late, key=lambda entry: entry[2])
        raise AssertionError(
            f"{len(late)} TX setup violations across {len({row[0] for row in late})} replies. "
            f"Worst case {case}, edge {edge}, stable {stable_fs / 1e6:.6f} ns, required 24.7 ns"
        )
