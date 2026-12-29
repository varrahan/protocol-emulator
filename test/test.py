# SPDX-License-Identifier: Apache-2.0
"""Black-box tests. The same programs run on the RTL and routed gate netlist."""
from pathlib import Path
import os
import random
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pec import BUILT, PROGRAMS, assemble, golden
from tools.host import Emulator, TX_READY


class BuiltProgram:
    """Read the exact pec output used by the board loader."""

    def __init__(self, name, directory="rtl"):
        self.path = BUILT / directory / f"{name}.bin"
        self.data = self.path.read_bytes()
        assert 0 < len(self.data) <= 2048 and len(self.data) % 8 == 0, self.path

    def image(self):
        return self.data

    def check_loop(self, span):
        report = self.path.with_suffix(".report").read_text()
        assert f"Normal loop {span} clocks " in report, report


def library_example(name):
    program = BuiltProgram(name, "stdlib")
    if name not in ("raw_rx", "raw_tx"):
        assert name in PROGRAMS and program.image() == golden(name), name
    return program


class Board:
    def __init__(self, dut):
        self.dut = dut
        self.req = 0

    async def reset(self, pins=0):
        d = self.dut
        d.ena.value = 1
        d.ui_in.value = self.req = 0
        d.uio_in.value = pins
        d.rst_n.value = 0
        # Give the integrated gates a low phase to latch synchronous reset
        # before the first rising edge, including between cocotb tests.
        if d._name == "sni_skew_tb" and (
            "SNI_CORE_DUTY_PCT" in os.environ or "SNI_CORE_JITTER_PS" in os.environ
        ):
            from sni_core_clock import start_sni_clock
            start_sni_clock(d)
        else:
            Clock(d.clk, 16_666, unit="ps").start(start_high=False)
        await ClockCycles(d.clk, 4)
        await self.cycles()
        assert self.oe == self.out == self.host == 0
        d.rst_n.value = 1
        await self.cycles(3)

    async def cycles(self, n=1):
        await ClockCycles(self.dut.clk, n, False)

    @property
    def oe(self):
        return int(self.dut.uio_oe.value)

    @property
    def out(self):
        return int(self.dut.uio_out.value)

    @property
    def host(self):
        return int(self.dut.uo_out.value)

    async def command(self, code, data=0, reject=False):
        payload = (code << 4) | data
        self.dut.ui_in.value = self.req | payload
        await self.cycles()
        self.req ^= 0x80
        self.dut.ui_in.value = self.req | payload
        await self.cycles(3)
        assert self.host & 0x80 == self.req, "ACK missing"
        assert bool(self.host & 0x40) == reject, (code, data, self.host)
        return self.host & 15

    async def load(self, channel, program):
        await self.command(0, channel)
        await self.command(1, 0)
        if isinstance(program, BuiltProgram):
            image = program.image()
        elif isinstance(program, bytes):
            image = program  # Includes deliberately corrupted images for fault tests.
        else:
            image = assemble(program)
        for byte in image:
            await self.command(2, byte >> 4)
            await self.command(2, byte & 15)
        assert await self.command(7, 8) == 0
        last = await self.command(7, 9) | ((await self.command(7, 10)) << 4)
        assert (last + 1) * 8 == len(image)
        if isinstance(program, BuiltProgram):
            self.dut._log.info("Loaded pec image %s on channel %d", program.path.relative_to(BUILT), channel)

    async def enqueue(self, byte):
        await self.command(3, byte & 15)
        await self.command(4, byte >> 4)

    async def receive(self):
        assert await self.command(7) & 1
        return await self.command(5) | ((await self.command(6)) << 4)

    async def until(self, condition, limit=200):
        for _ in range(limit):
            if condition():
                return
            await self.cycles()
        raise AssertionError(f"timeout, host={self.host:02x}, pins={self.out:02x}, oe={self.oe:02x}")


# Run first, before a capture or SRAM fetch can mask unknown power-up bits.
@cocotb.test()
async def capture_width_after_reset(dut):
    """Check both idle packet engines and raw capture widths after a cold reset."""
    b = Board(dut)
    await b.reset()
    chip = dut.user_project
    if hasattr(chip, "lane0"):
        for channel in (chip.lane0, chip.lane1):
            assert int(channel.stream.state.value) == 0
    else:
        nets = {h._name: h for h in chip if ".stream.state[" in h._name}
        for lane in range(2):
            for bit in range(5):
                name = f"lane{lane}.stream.state[{bit}]"
                assert nets[name].value == 0, name
    for lane in range(2):
        await b.command(0, lane)
        for nibble in range(4):
            value = await b.command(1, 5 + nibble)
            assert value == 0, (lane, nibble, value)


@cocotb.test()
async def host_driver_spi_loopback(dut):
    """Use the unmodified blocking loader and a wire from MOSI to MISO."""
    b = Board(dut)
    await b.reset()
    port = [0, 0]

    @resume
    async def delay(us):
        dut.ui_in.value = port[0]
        for _ in range(4 * us):  # accelerated board polling, still slower than ACK
            dut.uio_in.value = (b.out & 2) << 1
            await b.cycles()
        port[1] = b.host

    @bridge
    def transact():
        h = Emulator(lambda x: port.__setitem__(0, x), lambda: port[1], delay)
        assert h.revision() == 6
        h.set_wake_mask(1, 9)
        assert h.wake_mask(1) == 9 and h.wake_mask(0) == 0
        h.load(0, library_example("spi_mode0").image())
        assert h.event_status(0) == (0, False, False)
        assert h.receive(0) is None
        assert h.send(0, 0xD5)
        assert h.queue_levels(0) == (1, 0)
        h.start(0)
        for _ in range(16):
            byte = h.receive(0)
            if byte is not None:
                break
        assert byte == 0xD5
        h.stop(0)
        assert h.status(0) == TX_READY
        for value in range(8):
            assert h.send(0, value)
        assert h.queue_levels(0) == (8, 0)
        assert not h.send(0, 1)

    await transact()
    assert b.oe == 0


@cocotb.test()
async def wake_masks(dut):
    """Mask readback, rejection, reset and one-cycle wakes on either lane."""
    b = Board(dut)
    await b.reset()
    for lane in range(2):
        await b.load(lane, ["nop when=pins:---1:---0 pins=--1-",
                            "nop when=pins:1---:0--- pins=-1--", "nop when=tx hit=2"])
        for mask in range(16):
            await b.command(0, 4 | (mask & 3))
            await b.command(0, 8 | (mask >> 2))
            assert await b.command(0, 2) == mask
        await b.command(0, 4 | (lane + 1))
        await b.command(0, 8)
    await b.command(1, 3)
    for lane in range(2):
        await b.command(0, lane)
        await b.command(0, 7, reject=True)
        await b.command(0, 11, reject=True)
        assert await b.command(0, 2) == lane + 1
    # P3 was masked on both lanes. Its old rise must not look like a
    # new edge to the second row. P0 is mandatory even on lane 1.
    dut.uio_in.value = 0x88
    await b.cycles(20)
    dut.uio_in.value = 0x99
    await b.cycles()
    dut.uio_in.value = 0x88
    await b.cycles(2)
    assert b.out == b.oe == 0x22
    await b.cycles(16)
    assert b.out == b.oe == 0x22
    dut.uio_in.value = 0
    await b.cycles(12)
    dut.uio_in.value = 0x88
    await b.cycles(3)
    assert b.out == b.oe == 0x66
    await b.command(1, 2)
    assert await b.command(0, 2) == 2
    await b.command(1, 0)
    assert await b.command(0, 2) == 0
    await b.command(0, 0)
    assert await b.command(0, 2) == 1
    dut.ena.value = 0
    dut.ui_in.value = b.req = 0
    await b.cycles(3)
    dut.ena.value = 1
    await b.cycles(3)
    assert await b.command(0, 2) == 0


@cocotb.test()
async def wake_previous_and_abort(dut):
    """A previous-only test and a WATCH can depend on different pins."""
    b = Board(dut)
    await b.reset()
    await b.load(0, ["watch abort=1---:0--- on_abort=handler",
                     "nop when=pins:----:---1 pins=--1-",
                     "nop when=tx hit=2", "handler: nop pins=-1-- hit=2"])
    await b.command(1, 1)
    await b.cycles(32)
    dut.uio_in.value = 1
    await b.cycles(3)
    assert b.oe == 0
    await b.cycles()
    assert b.out == b.oe == 2
    await b.cycles(16)
    dut.uio_in.value = 9
    await b.cycles()
    dut.uio_in.value = 1
    await b.cycles(2)
    assert b.oe == 0
    await b.cycles()
    assert b.out == b.oe == 4
    assert await b.command(7, 14) & 3 == 1


@cocotb.test()
async def full_table_boundary(dut):
    b = Board(dut)
    await b.reset()
    p = ["nop hit=255"]
    for _ in range(254):
        p.append("halt")
    p.append("nop pins=1010 hit=255")
    await b.load(1, p)
    await b.command(2, 0, reject=True)
    await b.command(1, 1)
    await b.cycles(2)
    assert b.oe == 0xF0 and b.out == 0xA0
    await b.command(1, 2)
    assert b.oe == 0


@cocotb.test()
async def loader_and_fail_safe(dut):
    b = Board(dut)
    await b.reset()
    await b.command(1, 1, reject=True)  # empty
    await b.command(1, 3, reject=True)
    await b.command(2, 1)
    await b.command(1, 1, reject=True)  # partial
    await b.command(4, 0, reject=True)
    await b.command(5, reject=True)
    await b.command(6, reject=True)
    assert b.oe == 0
    p = [
        "nop pins=0z11",
        "halt when=after:12",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles()
    assert b.oe == 11 and b.out == 3
    await b.command(2, 8, reject=True)
    await b.command(1, 1, reject=True)
    await b.cycles(4)
    assert b.oe == 0 and b.host & 0x30 == 0
    assert await b.command(7) == 6  # clean HALT
    # Deliberately point outside the new, shorter image. No stale row executes.
    await b.command(1, 0)
    for c in "010000000aa00000":
        await b.command(2, int(c, 16))
    await b.command(1, 1)
    await b.cycles()
    assert b.oe == 0
    assert await b.command(7) == 10
    # An empty pull and the ninth unconsumed push must fault and release.
    for action in ("pull", "push"):
        bad = [f"{action} pins=--11 hit=0"]
        await b.load(0, bad)
        await b.command(1, 1)
        await b.cycles(1 if action == "pull" else 9)
        assert b.oe == 0 and await b.command(7) & 8
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles()
    dut.ena.value = 0
    await b.cycles()
    assert b.oe == b.out == b.host == 0
    dut.ui_in.value = b.req = 0
    dut.ena.value = 1
    await b.command(1, 1, reject=True)


@cocotb.test()
async def randomized_parallel_actions(dut):
    """Compare outputs every clock, including waits, against a bit-list model."""
    b = Board(dut)
    await b.reset(8)
    rng = random.Random(0x60_08_04)
    p = []
    expected = []
    # P3 is a dedicated stimulus input. The other three pins are outputs.
    samples = [1, 1] + [rng.randrange(2) for _ in range(640)]
    levels = ["z"] * 3
    rx, tx = [0] * 8, [0] * 8  # MSB first
    for _ in range(128):
        wait = rng.randint(1, 5)
        expected.extend([levels.copy() for _ in range(wait-1)])
        output = rng.randrange(3)
        pins = [rng.choice("-01z") for _ in range(3)]
        pins[output] = "-"
        send = rng.choice(["msb", "lsb", "od"])
        sample = rng.choice(["msb", "lsb", "clear", "none"])
        op = rng.choice(["load", "nop", "copy"])
        imm = rng.randrange(256) if op == "load" else 0
        action = f"load {imm}" if op == "load" else op
        operand = "clear" if sample == "clear" else f"{sample}:P3"
        p.append(f"{action} when=after:{wait} pins=-{''.join(pins[::-1])} "
                 f"send={send}:P{output} sample={operand}")
        for pin, level in enumerate(pins):
            if level != "-":
                levels[pin] = level
        if send == "lsb":
            bit = tx.pop()
            tx.insert(0, 0)
        else:
            bit = tx.pop(0)
            tx.append(0)
        levels[output] = "z" if send == "od" and bit else str(bit)
        incoming = samples[len(expected)]
        if sample == "msb":
            rx = rx[1:] + [incoming]
        elif sample == "lsb":
            rx = [incoming] + rx[:-1]
        elif sample == "clear":
            rx = [0] * 8
        if op == "load":
            tx = [int(c) for c in f"{imm:08b}"]
        elif op == "copy":
            tx = rx.copy()
        expected.append(levels.copy())
    p.append("halt")
    await b.load(0, p)
    await b.command(1, 1)
    for clock, levels in enumerate(expected):
        dut.uio_in.value = samples[clock+2] << 3
        await b.cycles()
        assert b.oe == sum(1 << i for i, c in enumerate(levels) if c != "z"), clock
        assert b.out == sum(1 << i for i, c in enumerate(levels) if c == "1"), clock
    await b.cycles()
    assert b.oe == 0 and await b.command(7) == 6


@cocotb.test()
async def parallel_events(dut):
    """Check simultaneous main match, pin abort and deadline on exact cycles."""
    b = Board(dut)
    await b.reset()
    p = [
        "nop pins=---1",
        "watch abort=1---:0--- on_abort=abort timeout=5 on_timeout=expired",
        "push when=pins:-1-- pins=--1-",
        "watch",  # disarm on the normal path
        "nop hit=4",
        "abort: nop pins=--01 hit=abort",
        "expired: nop pins=--10 hit=expired",
    ]
    await b.load(0, p)
    # First monitored clock is clock 3. Stimulus takes two pipeline clocks.
    for event_clock, value, cause in [(2, 4, 0), (2, 12, 1), (5, 0, 2),
                                      (5, 4, 2), (5, 12, 1)]:
        dut.uio_in.value = 0
        await b.command(1, 1)
        for cycle in range(1, 10):
            if cycle == event_clock:
                dut.uio_in.value = value
            await b.cycles()
            if cycle < 2 + event_clock:
                assert (b.oe, b.out) == (1, 1)
            elif not cause:
                assert (b.oe, b.out) == (3, 3)
            elif cycle == 2 + event_clock:
                assert (b.oe, b.out) == (0, 0)
            else:
                assert (b.oe, b.out) == (3, cause)
        assert await b.command(7, 14) == cause
        assert await b.command(7, 13) == int(cause == 0)
        if not cause:
            assert await b.receive() == 0
        await b.command(1, 2)
        assert await b.command(7, 14) == 0


@cocotb.test()
async def guard_across_branches(dut):
    b = Board(dut)
    await b.reset()
    p = [
        "watch timeout=14 on_timeout=expired",
        "nop pins=---1",
        "nop pins=---0 hit=1",
        "expired: halt",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    assert await b.command(7, 14) == 4  # armed while alternating two rows
    for tick in range(5, 15):
        await b.cycles()
        assert (b.oe, b.out) == (1, 1 - (tick & 1))
    await b.cycles()
    assert b.oe == 0 and b.host & 16
    await b.cycles()
    assert await b.command(7) == 6
    assert await b.command(7, 14) == 2

    # An abort can preempt a malformed operation. The handler still has to
    # lie inside the image. No side effects from the cancelled PULL.
    for target in (2, 3):
        await b.command(1, 0)
        words = [0x0100000100000F00 | target, 0x010100000AA00100, 0x0202000000000800]
        for word in words:
            for nibble in f"{word:016x}":
                await b.command(2, int(nibble, 16))
        await b.command(1, 1)
        await b.cycles(3)
        assert b.oe == 0
        assert await b.command(7) == (6 if target == 2 else 10)


@cocotb.test()
async def fifo_simultaneous_pop_push(dut):
    b = Board(dut)
    await b.reset(8)
    for depth in (1, 8):
        p = []
        for _ in range(depth):
            p.append("push sample=msb:P3")  # each sample publishes 1
        p.append("push when=after:8")  # publish 0 exactly on host high read
        p.append("halt")
        await b.load(0, p)
        await b.command(1, 1)
        await b.cycles(depth)
        assert await b.command(5) == 1
        assert await b.command(6) == 0
        assert await b.command(7, 13) == depth
        assert await b.command(7) == 7
        received = [await b.receive() for _ in range(depth)]
        assert received == [1] * (depth-1) + [0]
        assert await b.command(7, 13) == 0


@cocotb.test()
async def tx_fifo_concurrent_refill(dut):
    """Commit host TX high on the exact clock of a pull, including bypass."""
    b = Board(dut)
    await b.reset()
    for initial in ([0xA5], [0x7E, 0x34, 0x00, 0xFF, 0x10, 0x24, 0x48]):
        expected = initial + [0xD3]
        p = []
        for i in range(len(expected)):
            p.append(f"pull when=after:{8 if i == 0 else 1}")
            for _ in range(8):
                p.append("nop send=msb:P0")
        p.append("halt")
        await b.load(0, p)
        for byte in initial:
            await b.enqueue(byte)
        await b.command(1, 1)
        await b.enqueue(expected[-1])  # eight clocks including the commit
        for i, byte in enumerate(expected):
            if i:
                await b.cycles()  # next pull
            got = 0
            for _ in range(8):
                await b.cycles()
                assert b.oe == 1
                got = (got << 1) | b.out
            assert got == byte
        assert await b.command(7) == 6
        assert await b.command(7, 12) == 0


@cocotb.test()
async def rx_backpressure_and_clear(dut):
    b = Board(dut)
    await b.reset(1)
    p = ["push when=space sample=msb:P0 hit=0"]
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles(20)
    assert await b.command(7, 13) == 8 and b.host & 16
    dut.uio_in.value = 0
    assert await b.receive() == 1
    # A full-queue miss waits for space. One replacement arrives after pop.
    await b.command(1, 2)
    assert await b.command(7, 13) == 8
    assert [await b.receive() for _ in range(8)] == [1]*7 + [0]
    await b.command(1, 1)
    await b.cycles(10)
    await b.enqueue(0xFF)
    await b.command(1, 0)
    assert await b.command(7, 12) == 0
    assert await b.command(7, 13) == 0
    await b.command(1, 1, reject=True)


@cocotb.test()
async def stateful_byte_actions(dut):
    """Loop P0 back to P1. The final bit and the ALU action share a clock."""
    b = Board(dut)
    await b.reset()
    p = []

    def transfer(action, register=0):
        last = action if action == "push" else f"{action} R{register}"
        for bit in range(8):
            p.append("nop send=msb:P0")
            operation = last if bit == 7 else "nop"
            p.append(f"{operation} when=after:4 sample=msb:P1")

    for index in range(4):
        p.append("pull when=tx")
        transfer("save", index)
    for index in range(4):
        p.append(f"restore R{index}")
        transfer("push")
    for index, action in [(0, "add"), (2, "xor"), (3, "cmp")]:
        p.append(f"restore R{index}")
        transfer(action, 1)
    p.append("nop when=!equal hit=bad miss=good")
    p.append("good: restore R1 hit=reply")
    p.append("bad: load 0xaa")
    p.append("reply:")
    transfer("push")
    p.append("halt")
    for ch in (0, 1):
        await b.load(ch, p)

    async def loopback():
        while True:
            dut.uio_in.value = (b.out & 0x11) << 1
            await b.cycles()

    link = cocotb.start_soon(loopback())
    for invert in (0, 1):
        expected = []
        for ch in (0, 1):
            await b.command(0, ch)
            x, y, z = 0xF9, 0x17 + ch, 0xF1
            result = ((x + y) & 255) ^ z
            values = [x, y, z, result ^ ch ^ invert]
            for byte in values:
                await b.enqueue(byte)
            expected.append(values + [0xAA if ch ^ invert else result])
        await b.command(1, 3)
        await b.cycles(510)
        assert b.oe == 0 and b.host & 0x30 == 0
        for ch in (0, 1):
            assert await b.command(0, ch) == 7
            assert await b.command(7, 14) == (0 if ch ^ invert else 8)
            assert [await b.receive() for _ in range(5)] == expected[ch]
    link.cancel()
    await b.cycles()
    assert link.cancelled()


@cocotb.test()
async def streaming_fifos(dut):
    """Keep both channels busy with an ideal four-clock host command."""
    b = Board(dut)
    await b.reset()
    starts = [[], []]
    data = [[(i*193 + ch*11) & 255 for i in range(64)] for ch in (0, 1)]
    for ch in (0, 1):
        await b.load(ch, library_example("spi_mode0"))
        for value in data[ch][:8]:
            await b.enqueue(value)
        assert await b.command(7, 12) == 8
        await b.command(3, 0, reject=True)

    async def feedback():
        previous = 0
        for tick in range(7000):
            dut.uio_in.value = (b.out & 0x22) << 1
            active = b.oe & ~b.out
            for ch, cs in enumerate((8, 128)):
                if active & ~previous & cs:
                    starts[ch].append(tick)
            previous = active
            await b.cycles()

    link = cocotb.start_soon(feedback())
    await b.command(1, 3)
    tx, rx = [8, 8], [0, 0]
    for _ in range(1000):
        for ch in (0, 1):
            status = await b.command(0, ch)
            assert status & 12 == 0
            if status & 2 and tx[ch] < 64:
                await b.enqueue(data[ch][tx[ch]])
                tx[ch] += 1
            if status & 1:
                value = await b.command(5) | ((await b.command(6)) << 4)
                assert value == data[ch][rx[ch]]
                rx[ch] += 1
        if min(rx) == 64:
            break
    assert tx == rx == [64, 64]
    await link
    assert starts[0] == starts[1] and len(starts[0]) == 64
    assert all(y-x == 104 for x, y in zip(starts[0], starts[0][1:]))


@cocotb.test()
async def two_channels_counter_and_peer_event(dut):
    b = Board(dut)
    await b.reset()
    a = [
        "set_count 5 pins=---1",
        "dec when=count hit=1 miss=2",
        "mark 1 pins=---0",
        "halt when=after:4",
    ]
    c = [
        "nop when=peer pins=--1-",
        "halt when=!peer",
    ]
    await b.load(0, a)
    await b.load(1, c)
    await b.command(1, 3)
    seen = []
    for _ in range(13):
        await b.cycles()
        seen.append((b.oe, b.out))
    assert seen == [(1, 1)]*7 + [(1, 0)] + [(33, 32)]*3 + [(32, 32), (0, 0)]


@cocotb.test()
async def uart_full_duplex(dut):
    b = Board(dut)
    await b.reset(0x10)
    await b.load(0, library_example("uart_tx"))
    await b.enqueue(0xA6)
    assert await b.command(7) & TX_READY
    await b.load(1, library_example("uart_rx"))
    await b.command(1, 3)
    await b.cycles()
    assert b.oe == 1 and b.out == 1
    # Drive a differently phased peer with a 520-clock bit time. Observe TX
    # at both boundaries of every 521-clock cell, including start and stop.
    remote = [0] + [(0x39 >> i) & 1 for i in range(8)] + [1]

    async def peer():
        await b.cycles(23)
        for bit in remote:
            dut.uio_in.value = bit << 4
            await b.cycles(520)

    driver = cocotb.start_soon(peer())
    for bit in [0] + [(0xA6 >> i) & 1 for i in range(8)] + [1]:
        await b.cycles()
        assert b.out == bit
        await b.cycles(520)
        assert b.out == bit and b.oe == 1
    await driver
    assert await b.receive() == 0x39
    assert b.host & 0x30 == 0x30
    # Changing just the RX channel leaves TX high and running.
    await b.command(1, 0)
    assert b.host & 0x30 == 0x10 and b.out == 1
    dut.rst_n.value = 0
    await b.cycles()
    assert b.host == b.oe == b.out == 0


@cocotb.test()
async def uart_start_validation(dut):
    """Check false starts, back-to-back frames with baud error and a bad stop."""
    b = Board(dut)
    await b.reset(1)
    await b.load(0, library_example("uart_rx"))
    await b.command(1, 1)
    await b.cycles(30)

    async def drive(level, clocks):
        dut.uio_in.value = level
        await b.cycles(clocks)

    # A low that ends before the start-bit midpoint must not enqueue 0xFF.
    for width in (1, 3, 180, 259):
        await drive(0, width)
        await drive(1, 5400)
        assert await b.command(7, 13) == 0, width
        assert b.host & 0x10

    for period in (511, 520, 521, 531):
        values = (0x00, 0xFF, 0xA5, 0x39)
        for byte in values:
            for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
                await drive(bit, period)
        assert await b.command(7, 13) == len(values)
        for byte in values:
            assert await b.receive() == byte, (period, byte)

    await drive(0, 5400)
    assert await b.command(7) == 6  # Clean halt, no byte published.
    assert b.oe == 0


@cocotb.test()
async def ps2_frames(dut):
    """Receive device frames and recover from timeouts, bad parity and bad stops."""
    b = Board(dut)
    await b.reset(3)
    await b.load(0, library_example("ps2_rx"))
    await b.command(1, 1)

    # 15 kHz device clock. Data changes midway through the high phase.
    async def send_bit(bit):
        dut.uio_in.value = 1 | (bit << 1)
        await b.cycles(1000)
        dut.uio_in.value = bit << 1
        await b.cycles(2000)
        dut.uio_in.value = 1 | (bit << 1)
        await b.cycles(1000)
        assert b.oe == 0

    # Abandon a partial frame and let WATCH return to the start detector.
    await send_bit(0)
    await send_bit(1)
    await b.cycles(65536)
    assert await b.command(7, 13) == 0

    for byte, bad_parity, stop in [(0x1C, False, 1), (0x73, True, 1),
                                   (0x7A, False, 0), (0xF0, False, 1)]:
        bits = [(byte >> i) & 1 for i in range(8)]
        parity = 1 ^ (sum(bits) & 1) ^ bad_parity
        for bit in [0] + bits + [parity, stop]:
            await send_bit(bit)
        dut.uio_in.value = 3
        valid = stop and not bad_parity
        assert await b.command(7, 13) == int(valid), (byte, bad_parity, stop)
        if valid:
            assert await b.receive() == byte
        assert await b.command(7) == TX_READY
        assert b.host & 0x10


@cocotb.test()
async def spi_all_modes(dut):
    b = Board(dut)
    await b.reset()
    for mode in range(4):
        await b.load(0, library_example(f"spi_mode{mode}"))
        await b.enqueue(0xD3)
        await b.command(1, 1)
        idle, phase = divmod(mode, 2)
        await b.cycles(3)
        assert b.oe == 11 and b.out & 9 == idle
        tx, response = 0, 0x6D
        for edge in range(16):
            if edge % 2 == phase:
                dut.uio_in.value = ((response >> (7-edge//2)) & 1) << 2
            await b.cycles(5)
            assert b.out & 9 == (idle ^ (edge & 1))
            await b.cycles()
            assert b.out & 9 == (idle ^ 1 ^ (edge & 1))
            if edge % 2 == phase:
                tx = (tx << 1) | ((b.out >> 1) & 1)
        await b.cycles(6)
        assert b.out & 9 == 8 + idle and tx == 0xD3
        assert await b.receive() == response


@cocotb.test()
async def spi_channel_to_channel(dut):
    """Connect corresponding pins and let the two programs do all the work."""
    b = Board(dut)
    await b.reset(0x88)
    await b.load(0, library_example("spi_query"))
    await b.load(1, library_example("spi_responder"))

    async def wire():
        while True:
            controller, target = b.oe & 15, b.oe >> 4
            assert not controller & target, "two drivers on the same wire"
            # Idle CS high. Undriven MISO reads zero.
            bus = b.out & controller | (b.out >> 4) & target | (8 & ~controller)
            dut.uio_in.value = bus | (bus << 4)
            await b.cycles()

    cable = cocotb.start_soon(wire())
    await b.command(1, 3)
    for opcode, expected in [(0xA1, 0xA5), (0xA3, 0x5A), (0x07, 0xFF)]:
        await b.command(0, 0)
        await b.enqueue(opcode)
        await b.cycles(370)
        assert await b.receive() == expected
        assert b.oe == 11 and b.host & 0x30 == 0x30
    # Change both programs and exchange a complete burst without host polling.
    await b.load(0, BuiltProgram("fast_query"))
    values = [0x81, 0x7F, 1, 0xFF, 42, 3, 0xE5, 9]
    for value in values:
        await b.enqueue(value)
    await b.load(1, library_example("spi_accumulator"))
    await b.command(1, 3)
    await b.cycles(1650)
    assert await b.command(0, 0) == 3
    assert await b.command(7, 13) == 8
    total = 0
    for value in values:
        total = (total + value) & 255
        assert await b.receive() == total
    assert await b.command(0, 1) == 2
    assert await b.command(7, 14) == 1  # deselect observed by the pin guard
    cable.cancel()
    await b.cycles()
    assert cable.cancelled()


@cocotb.test()
async def compiler_buffer_check(dut):
    """Compare both schedules on the same clocks and measure the SRAM round trip."""
    b = Board(dut)
    await b.reset()
    optimized = BuiltProgram("buffer_check")
    await b.load(0, BuiltProgram("buffer_check.no-opt"))
    await b.load(1, optimized)
    await b.command(1, 3)
    marks = []
    previous = 0
    for tick in range(150):
        driven = b.out & b.oe
        assert b.oe & 15 == b.oe >> 4
        assert driven & 15 == driven >> 4
        if driven & 1 and not previous & 1:
            marks.append(tick)
        if driven & 2 and not previous & 2:
            assert tick == marks[-1] + 4
        if previous & 1 and not driven & 1:
            assert driven & 2 and tick == marks[-1] + 11
        previous = driven
        await b.cycles()
    assert len(marks) == 3
    assert marks[1] - marks[0] == marks[2] - marks[1] == 41
    optimized.check_loop(f"39..{marks[1] - marks[0]}")


@cocotb.test()
async def library_inline_outputs(dut):
    """Check both inline primitives against the predicted period and every pin sample."""
    result = BuiltProgram("mixed")
    b = Board(dut)
    await b.reset()
    await b.load(0, result)
    await b.command(1, 1)
    await b.until(lambda: b.oe == 4)
    expected = [(4, 4)]
    for bit in [0] + [(0x96 >> i) & 1 for i in range(8)] + [1]:
        expected.extend([(4, 4 * bit)] * 10)
    expected.extend([(4, 4)] * 2)  # End of stop delay and load of the pulse byte.
    for i in reversed(range(8)):
        high = 5 if (0xa5 >> i) & 1 else 2
        expected.extend([(6, 6)] * high + [(6, 4)] * (8 - high))
    expected.extend([(6, 4), (0, 0)])  # Pulse completion and loop release.
    result.check_loop(len(expected))
    for tick, (oe, out) in enumerate(expected * 2):
        assert (b.oe, b.out & oe) == (oe, out), tick
        await b.cycles()


@cocotb.test()
async def programmable_spi_target(dut):
    b = Board(dut)
    await b.reset(8)
    await b.load(0, BuiltProgram("spi_responder"))
    await b.command(1, 1)
    # Abort partway through an opcode, then send a new complete request.
    for level in [0, 1, 0, 1]:
        dut.uio_in.value = level | 2
        await b.cycles(6)
    dut.uio_in.value = 8
    await b.cycles(9)
    assert b.oe == 0
    for opcode, expected in [(0xA0, 0x3C), (0xA1, 0xA5), (0xA2, 0xC3),
                             (0xA3, 0x5A), (0xB3, 0xFF), (0x00, 0xFF)]:
        dut.uio_in.value = 0
        await b.cycles(9)
        result = 0
        for pos in range(16):
            mosi = ((opcode >> (7-pos)) & 1) << 1 if pos < 8 else 0
            dut.uio_in.value = mosi
            await b.cycles(6)
            if pos >= 8:
                assert b.oe == 4
                result = (result << 1) | ((b.out >> 2) & 1)
            dut.uio_in.value = mosi | 1
            await b.cycles(6)
        assert result == expected, (opcode, expected, result)
        dut.uio_in.value = 8
        await b.cycles(9)
        assert b.oe == 0


@cocotb.test()
async def open_drain_i2c(dut):
    b = Board(dut)
    await b.reset(3)
    for rate, nack, stretch in [(400000, None, 0), (400000, 8, 17),
                                (400000, 17, 0), (100000, None, 11)]:
        await b.load(0, library_example(f"i2c_{rate//1000}k"))
        await b.enqueue(0xB6)
        await b.command(1, 1)
        await b.until(lambda: b.oe == 2)  # START
        old, ack = 1, False
        bits, edges = [], []
        remaining = stretch
        for tick in range(14000):
            assert b.out == 0 and b.oe < 4
            bus = (~b.oe) & 3
            if remaining and not (old & 1) and (bus & 1) and len(bits) == 3:
                bus &= ~1
                remaining -= 1
            # A target drives ACK for the entire ninth SCL high.
            if not (old & 1):
                ack = len(bits) in (8, 17) and len(bits) != nack
            if ack:
                bus &= ~2
            if not (old & 1) and bus & 1:
                bits.append(bus >> 1)
                edges.append(tick)
            if old == 1 and bus == 3:
                break  # STOP
            dut.uio_in.value = bus
            old = bus
            await b.cycles()
        else:
            raise AssertionError("I2C transaction did not stop")
        dut.uio_in.value = 3
        expected = [int(x) for x in "10100000"] + [int(nack == 8)]
        if nack != 8:
            expected += [int(x) for x in "10110110"] + [int(nack == 17)]
        assert bits == expected + [0]  # final SCL rise sets up STOP
        assert edges[3] - edges[2] == 60_000_000//rate + stretch
        assert await b.receive() == int(nack is not None)


@cocotb.test()
async def i2c_bus_free(dut):
    """Measure STOP to the next START on queued writes with delayed pull-ups."""
    b = Board(dut)
    await b.reset(3)

    async def measure_gap(rate, rise_ticks):
        dut.uio_in.value = 3
        await b.load(0, library_example(f"i2c_{rate//1000}k"))
        await b.enqueue(0x50)
        await b.enqueue(0xAA)
        await b.command(1, 1)
        # No target drives ACK. Both lines fall immediately and return high
        # rise_ticks clocks after release. Observe the bus, not the OE bits.
        old, stop = 3, None
        rise = [0, 0]
        for tick in range(16000):
            oe = b.oe
            assert b.out == 0 and oe < 4
            bus = 0
            for pin in (0, 1):
                if oe & (1 << pin):
                    rise[pin] = tick + 1 + rise_ticks
                elif tick >= rise[pin]:
                    bus |= 1 << pin
            dut.uio_in.value = bus
            if old == 1 and bus == 3:
                stop = tick
            if old == 3 and bus == 1 and stop is not None:
                await b.command(1, 2)
                assert await b.receive() == 1  # Address NACK on first write.
                return tick - stop
            old = bus
            await b.cycles()
        raise AssertionError(f"No second START at {rate} Hz with {rise_ticks} clocks to high")

    # NXP UM10204 Table 11, tBUF at 60 MHz. Fast mode 1.3 us, standard 4.7 us.
    for rate, delay, minimum in [(400000, 15, 78), (100000, 45, 282)]:
        for rise_ticks in (0, delay):
            gap = await measure_gap(rate, rise_ticks)
            assert gap >= minimum, (rate, rise_ticks, gap, minimum)


@cocotb.test()
async def transfer_boundaries(dut):
    """One issue edge, then the configured phases, including both 12-bit limits."""
    b = Board(dut)
    await b.reset(4)
    for n, (a, c) in enumerate(((1, 1), (3, 2), (4, 7), (7, 4), (3, 9),
                                (7, 6), (1, 4), (4, 4), (4096, 4096)), 1):
        bits, mode, lsb = n if n < 9 else 1, n % 4, n in (2, 3, 5, 8)
        idle, phase = divmod(mode, 2)
        p = [
            "load 182",
            f"transfer first={a} second={c} bits={bits} mode={mode} lsb={int(lsb)} clock=P0 tx=P1 rx=P2",
            "push",
            "halt",
        ]
        await b.load(0, p)
        await b.command(1, 1)
        await b.cycles(2)
        for i in range(bits):
            for half, duration in enumerate((a, c)):
                if duration > 1:
                    await b.cycles(duration-1)
                assert b.out & 1 == idle ^ half
                await b.cycles()
                assert b.out & 1 == idle ^ half ^ 1
                if half == phase:
                    assert (b.out >> 1) & 1 == (0xB6 >> (i if lsb else 7-i)) & 1
        await b.cycles(2)
        assert b.oe == 0
        assert await b.receive() == ((1 << bits)-1) << (8-bits if lsb else 0)


@cocotb.test()
async def conditional_timing(dut):
    """A short high level cannot qualify. Sampling waits two extra clocks."""
    b = Board(dut)
    await b.reset()
    p = [
        "wait_level pin=P3 level=1 clocks=4",
        "nop pins=-1--",
        "transfer first=4 second=5 clock=P0 rx=P1 sample_delay=2 bits=1",
        "push",
        "halt",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles(2)
    dut.uio_in.value = 8
    await b.cycles(3)
    dut.uio_in.value = 0
    await b.cycles(8)
    assert b.oe == 0
    dut.uio_in.value = 8
    await b.cycles(6)
    assert b.oe == 0
    await b.cycles()
    assert b.out == 4
    await b.cycles(4)
    dut.uio_in.value = 10  # becomes visible after the leading edge
    await b.cycles()
    assert b.out == 5
    await b.cycles(7)
    assert await b.receive() == 1


@cocotb.test()
async def pulse_train_and_meter(dut):
    b = Board(dut)
    await b.reset()
    await b.load(0, library_example("pulse_tx"))
    await b.enqueue(0xA5)
    await b.load(1, library_example("pulse_meter"))
    await b.command(1, 3)
    await b.cycles(2)
    for i in range(8):
        width = 42 if 0xA5 & (128 >> i) else 21
        for t in range(75):
            await b.cycles()
            assert (b.oe, b.out) == (1, int(t < width)), (i, t)
            dut.uio_in.value = b.out << 4
    await b.command(0, 1)
    assert await b.receive() == 42 and await b.receive() == 0
    assert await b.command(1, 4) == 4  # sticky even after clean halt
    await b.command(1, 2)
    assert await b.command(1, 4) == 0


@cocotb.test()
async def pulse_filter_and_overflow(dut):
    b = Board(dut)
    await b.reset(1)
    p = [
        "capture pin=P0 high=0 minimum=3",
        "nop when=after:16 pins=---z",
        "nop when=!captured hit=2 miss=3",
        "halt",
    ]
    await b.load(0, p)
    for width in (301, 65538):
        await b.command(1, 1)
        await b.cycles(3)
        dut.uio_in.value = 0
        await b.cycles(2)
        dut.uio_in.value = 1
        await b.cycles(4)
        assert await b.command(1, 4) == 1
        dut.uio_in.value = 0
        await b.cycles(width)
        dut.uio_in.value = 1
        await b.cycles(8)
        assert await b.command(7) == 6
        assert await b.command(1, 4) == (12 if width > 65535 else 4)
        parts = [await b.command(1, i) for i in range(5, 9)]
        assert sum(v << (4*i) for i, v in enumerate(parts)) == min(65535, width)


@cocotb.test()
async def transfer_cancel_and_fault(dut):
    b = Board(dut)
    await b.reset()
    p = [
        "watch abort=1--- on_abort=end timeout=97 on_timeout=end",
        "transfer first=6 second=6 clock=P0 tx=P1 rx=P2",
        "push",
        "end: halt",
    ]
    await b.load(0, p)
    for early in (True, False):
        dut.uio_in.value = 0
        await b.command(1, 1)
        await b.cycles(2)
        if early:
            dut.uio_in.value = 8
        await b.cycles(3 if early else 96)
        assert b.oe == 0
        assert await b.command(7, 14) == (1 if early else 2)
        assert await b.command(7, 13) == 0 and await b.command(7) == 6
    for delay in (3, 8, 12, 41, 89):
        await b.command(1, 1)
        await b.cycles(delay)
        await b.command(1, 2)
        assert b.oe == 0 and await b.command(7, 13) == 0
    # Invalid raw clock/TX overlap and read before capture: no output commit.
    for word in (0x0000000000001F60, 0x0000000000001F0A):
        await b.command(1, 0)
        for nibble in f"{word:016x}":
            await b.command(2, int(nibble, 16))
        await b.command(1, 1)
        await b.cycles()
        assert b.oe == 0 and await b.command(7) == 10


@cocotb.test()
async def external_clock_and_release(dut):
    b = Board(dut)
    await b.reset()
    p = [
        "load 167",
        "transfer source=edge clock=P0 tx=P1 rx=P2 release=1",
        "push",
        "halt",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles(4)
    for i in range(8):
        data = ((0xC5 >> (7-i)) & 1) << 2
        dut.uio_in.value = data
        await b.cycles(5+i)
        assert b.oe == 2 and b.out == (0xA7 >> (7-i) & 1) << 1
        dut.uio_in.value = data | 1
        await b.cycles(7+i)
        dut.uio_in.value = data
        await b.cycles(3)
    assert b.oe == 0
    await b.cycles(2)
    assert await b.receive() == 0xC5


@cocotb.test()
async def predicate_sleep_and_wake(dut):
    """A one-clock pin event wakes a conditional ALU action without a bubble."""
    b = Board(dut)
    await b.reset()
    p = [
        "cmp R0 when=pins:1---:0--- pins=---1",
        "nop when=equal pins=---0",
        "nop when=after:257 pins=---1",
        "pull when=tx pins=--1-",
        "nop send=msb:P2",
        "nop when=tx hit=3",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles(1024)
    assert b.oe == 0
    dut.uio_in.value = 8
    await b.cycles()
    dut.uio_in.value = 0
    await b.cycles()
    assert b.oe == 0
    await b.cycles()
    assert b.oe == b.out == 1
    await b.cycles()
    assert b.oe == 1 and b.out == 0
    await b.cycles(256)
    assert b.out == 0
    await b.cycles()
    assert b.out == 1
    await b.cycles(1024)
    await b.enqueue(0x80)
    assert b.oe == b.out == 1
    await b.cycles()
    assert b.oe == b.out == 3
    await b.cycles()
    assert b.oe == b.out == 7
    await b.cycles(32)
    await b.command(1, 2)
    assert b.oe == 0 and not b.host & 0x10
    await b.command(1, 1)
    await b.cycles(32)
    assert b.oe == 0 and b.host & 0x10
    dut.ena.value = 0
    await b.cycles()
    assert b.oe == b.host == 0


@cocotb.test()
async def timed_wait_interrupt(dut):
    """The deadline preempts a parked timer and starts a fresh handler delay."""
    b = Board(dut)
    await b.reset()
    p = [
        "nop pins=---1",
        "watch timeout=512 on_timeout=handler",
        "nop when=after:4096 pins=--1- hit=2",
        "handler: nop when=after:19 pins=--1-",
    ]
    # A miss to another PC must advance immediately.
    p.append("nop when=tx hit=4 miss=repeat")
    p.append("repeat:")
    p.append("dec hit=repeat")
    await b.load(1, p)
    await b.command(1, 1)
    await b.cycles(2 + 511)
    assert b.out == b.oe == 0x10
    await b.cycles()
    assert b.out == b.oe == 0
    await b.cycles(18)
    assert b.oe == 0
    await b.cycles()
    assert b.out == b.oe == 0x20
    await b.cycles()
    # Matched self-loops must execute every clock. Host reads pre-edge data.
    assert await b.command(7, 6) == 13
    assert await b.command(7, 6) == 9
    assert await b.command(7, 14) == 2


@cocotb.test()
async def watchdog_reload_and_disarm(dut):
    """Replace a live deadline, interrupt on the next cycle and disarm another."""
    b = Board(dut)
    await b.reset()
    p = []
    # The old deadline must still be far away when the replacement expires.
    p.append("watch timeout=16 on_timeout=bad")
    p.append("nop when=after:3")
    p.append("watch timeout=1 on_timeout=handler")
    p.append("push pins=--1-")
    p.append("bad:")
    p.append("halt")
    p.append("handler:")
    p.append("nop pins=---1")
    p.append("watch timeout=3 on_timeout=bad")
    p.append("watch")
    p.append("nop when=after:32 pins=---0")
    p.append("wait:")
    p.append("nop when=tx hit=wait")
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles(6)
    assert b.oe == 0 and b.host & 0x10
    await b.cycles()
    assert b.oe == b.out == 1
    await b.cycles(2 + 31)
    assert b.oe == b.out == 1
    await b.cycles()
    assert b.oe == 1 and b.out == 0
    assert await b.command(7, 14) == 0
    assert await b.command(7, 13) == 0


@cocotb.test()
async def watchdog_and_capture(dut):
    """Timeout preserves completed capture and cancels the unfinished one."""
    b = Board(dut)
    await b.reset()
    p = [
        "capture pin=P0",
        "watch timeout=64 on_timeout=handler",
        "nop when=tx hit=2",
        "handler: nop when=captured pins=--1- hit=park miss=missing",
        "missing: nop pins=---1",
        "park: nop when=tx hit=park",
    ]
    for lane in range(2):
        await b.load(lane, p)
    await b.command(1, 3)
    await b.cycles(2)
    dut.uio_in.value = 0x11
    await b.cycles(13)
    dut.uio_in.value = 0x10
    await b.cycles(64-13)
    assert b.oe == 0 and b.host & 0x30 == 0x30
    await b.cycles()
    assert b.oe == b.out == 2
    await b.cycles()
    assert b.oe == b.out == 0x12
    dut.uio_in.value = 0
    for lane in range(2):
        await b.command(0, lane)
        assert await b.command(7, 14) == 2
        assert await b.command(1, 4) == (0 if lane else 4)
        if not lane:
            assert await b.command(1, 5) == 13


@cocotb.test()
async def stopped_wakeup_boundary(dut):
    """Keep pin debug live and sample the first edge immediately after START."""
    b = Board(dut)
    await b.reset()
    p = [
        "nop when=pins:---1:---0 pins=--1- hit=1 miss=2",
        "nop hit=1",
        "nop pins=--0- hit=2",
    ]
    for lane in range(2):
        await b.load(lane, p)

    rng = random.Random(2701)
    for k in range(32):
        lane = k % 2
        await b.command(0, lane)
        for _ in range(11 + k):
            dut.uio_in.value = rng.randrange(256)
            dut.ui_in.value = b.req | rng.randrange(128)
            await b.cycles()
            assert b.oe == 0 and (b.host & 0xb0) == b.req
        bits = rng.randrange(256)
        dut.uio_in.value = bits
        assert await b.command(7, 3) == (bits >> (lane * 4)) & 15

        # Issue START or START_BOTH and place a rising edge across row zero.
        # The earlier high must not be reused as the previous sample.
        both = k % 3 == 0
        mask = 0x11 if both else 1 << (lane * 4)
        payload = 0x13 if both else 0x11
        dut.ui_in.value = b.req | payload
        dut.uio_in.value = 0x11
        await b.cycles()
        dut.ui_in.value = (b.req ^ 0x80) | payload
        dut.uio_in.value = 0
        await b.cycles()
        assert (b.host & 0x80) == b.req
        dut.uio_in.value = mask
        await b.cycles()
        assert (b.host & 0x80) == b.req
        dut.uio_in.value = 0
        await b.cycles()
        b.req ^= 0x80
        assert (b.host & 0xc0) == b.req and b.oe == 0
        await b.cycles()
        assert b.oe == b.out == mask * 2
        for n in range(2):
            await b.command(0, n)
            await b.command(1, 2)
        assert b.oe == 0

    dut.ena.value = 0
    dut.ui_in.value = 0
    await b.cycles(2)
    assert b.host == b.oe == 0
    dut.ena.value = 1
    b.req = 0
    await b.cycles(2)
    assert await b.command(7, 9) == 0
    await b.command(1, 1, reject=True)
