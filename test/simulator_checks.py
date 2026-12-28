# SPDX-License-Identifier: Apache-2.0
"""Differential checks use RTL internals, so only run on the pre-layout design."""
import cocotb

from test import Board, BuiltProgram
from pec import assemble, golden
from tools.simulator import Simulator


@cocotb.test()
async def simulator_spi_lockstep(dut):
    """The RTL runs pec images. The model runs the frozen golden images."""
    board = Board(dut)
    await board.reset(0x88)
    names = ("spi_responder", "spi_accumulator")
    models = []
    lanes = (dut.user_project.lane0, dut.user_project.lane1)
    for channel, name in enumerate(names):
        await board.load(channel, BuiltProgram(name))
        models.append(Simulator(golden(name), pins=8))
    await board.command(1, 3)
    signals = ("pc", "rx", "tx", "drive", "oe", "remaining", "cause", "busy",
               "count", "age", "equal", "mark", "done")
    probes = [[getattr(ch, name) for name in signals] + [ch.scratch[j] for j in range(4)]
              for ch in lanes]

    async def hold(level, clocks):
        dut.uio_in.value = level * 17
        for _ in range(clocks):
            await board.cycles()
            assert board.host & 0x30 == 0x30
            for model, name, probe in zip(models, names, probes):
                snap = model.step(level)
                expected = tuple(getattr(snap, key) for key in signals) + snap.regs
                actual = tuple(int(net.value) for net in probe)
                if actual != expected:
                    diffs = [(net._name, rtl, sim) for net, rtl, sim in zip(probe, actual, expected)
                             if rtl != sim]
                    raise AssertionError(f"{name} at {snap.cycle}, row {snap.row}: RTL vs model {diffs}")

    # Abort a partial byte, then exhaust the actual 60,000-clock frame guard.
    for pins in (0, 2, 3, 2, 3, 8):
        await hold(pins, 8)
    assert all(m.cause == 1 for m in models)
    await hold(0, 60010)
    assert board.oe == 0 and all(m.cause == 2 for m in models)
    await hold(8, 10)

    total = 0
    lookup = {0xa0: 0x3c, 0xa1: 0xa5, 0xa2: 0xc3, 0xa3: 0x5a}
    burst = [0x81, 0x7f, 1, 0xff, 42, 3, 0xe5, 9]
    for command in burst + list(range(256)):
        await hold(0, 9)
        reply = [0, 0]
        for pos in range(16):
            mosi = (command >> (7 - pos) & 1) << 1 if pos < 8 else 0
            await hold(mosi, 6)
            if pos >= 8:
                assert board.oe == 0x44
                for i in range(2):
                    reply[i] = (reply[i] << 1) | (board.out >> (4*i + 2) & 1)
            await hold(mosi | 1, 6)
        total = (total + command) & 255
        assert reply == [lookup.get(command, 0xff), total], (command, reply)
        await hold(8, 9)
        assert board.oe == 0
    dut._log.info("Compared %d clocks per lane, 264 SPI frames, abort and timeout", models[0].cycle)


@cocotb.test()
async def simulator_transfer_modes(dut):
    """Check timed sampling, stretch, pulses, a capture and SRAM byte traffic."""
    board = Board(dut)
    await board.reset()
    p = [
        "capture pin=P1",
        "transfer first=2 second=4 clock=P0 rx=P1 bits=1 sample_delay=2",
        "transfer first=3 second=2 source=stretch clock=P0 rx=P1 bits=1 mode=1",
        "load 165",
        "pulses pin=P2 period=9 zero_high=2 one_high=5",
        "wait_level pin=P0 level=1 clocks=3",
        "read_capture",
        "copy",
        "store_packet address=2047",
        "read_packet address=2047",
        "push",
        "halt",
    ]
    image = assemble(p)
    await board.load(0, image)
    await board.command(1, 1)
    ch = dut.user_project.lane0
    model = Simulator(image)
    for tick in range(200):
        pins = 2 if 3 <= tick < 9 else 1 if tick >= 18 else 0
        dut.uio_in.value = pins
        snap = model.step(pins)
        await board.cycles()
        for key in ("pc", "tx", "rx", "drive", "oe", "busy", "captured", "width", "done"):
            assert getattr(snap, key) == int(getattr(ch, key).value), (key, snap)
        if not model.running:
            break
    assert model.done and model.receive() == 6 and await board.receive() == 6


@cocotb.test()
async def simulator_i2c_tree(dut):
    """Resolve the bus independently and compare the compiled tree on every clock."""
    board = Board(dut)
    await board.reset(3)
    image = BuiltProgram("i2c_tree").image()
    await board.load(0, image)
    # Index SCL rises from zero. -1 holds SCL before START. None as a
    # stretch duration keeps SCL low through the entire watchdog window.
    cases = [
        # byte, NACK at, stretch at, clocks
        (0xb6, None, 3, 17),
        (0x00, 8, 8, 23),
        (0xff, 17, 12, 9),
        (0x55, None, -1, None),
        (0x2a, None, 3, None),
        (0x11, None, 12, None),
        (0x89, None, 18, None),
        (0x42, None, 17, 0),
    ]
    for byte, *_ in cases:
        await board.enqueue(byte)
    signals = ("pc", "tx", "rx", "drive", "oe", "busy", "count", "age",
               "remaining", "cause", "tx_used", "rx_used", "done")
    probes = [getattr(dut.user_project.lane0, key) for key in signals]
    for i, (byte, nack, stretch_at, duration) in enumerate(cases):
        old = 2 if stretch_at == -1 else 3
        dut.uio_in.value = old
        model = Simulator(image, pins=old, tx=[c[0] for c in cases[i:]])
        await board.command(1, 1)
        starts, stops, bits, rises = [], [], [], []
        ack, left = False, duration
        for tick in range(4100):
            assert board.out == 0 and board.oe < 4  # No driven highs or spare pins
            bus = ~board.oe & 3
            if stretch_at == -1:
                bus &= ~1
            elif not (old & 1):
                if bus & 1 and len(bits) == stretch_at and left != 0:
                    bus &= ~1
                    if left is not None:
                        left -= 1
                ack = len(bits) in (8, 17) and len(bits) != nack
            if ack:
                bus &= ~2
            if old == 3 and bus == 1:
                starts.append(tick)
            if old == 1 and bus == 3:
                stops.append(tick)
            if not (old & 1) and bus & 1:
                if len(bits) in (8, 17):
                    assert not (board.oe & 2), "controller must release SDA for ACK"
                bits.append(bus >> 1)
                rises.append(tick)
            old = bus
            dut.uio_in.value = bus
            await board.cycles()
            snap = model.step(bus)
            for key, net in zip(signals, probes):
                assert int(net.value) == getattr(snap, key), (cases[i], key, snap)
            assert model.running == bool(board.host & 0x10)
            if not board.host & 0x10:
                break
        assert board.oe == 0 and not (board.host & 0x10)
        assert await board.command(7, 0) & 12 == 4
        assert len(starts) == int(stretch_at != -1)
        assert len(stops) == int(duration is not None)
        expected = [int(b) for b in "10100000"] + [int(nack == 8)]
        if nack != 8:
            expected += [int(b) for b in f"{byte:08b}"] + [int(nack == 17)]
        expected.append(0)  # STOP setup
        if duration is None:
            expected = expected[:max(0, stretch_at)]
        else:
            assert rises[stretch_at] - rises[stretch_at - 1] == 150 + duration
            assert tick - stops[0] >= 84
        assert bits == expected, cases[i]
        status = 2 if duration is None else int(nack is not None)
        assert await board.command(7, 6) == int(status != 0)
        assert await board.command(7, 14) == (2 if status == 2 else 0)
        assert await board.command(7, 12) == len(cases) - i - 1
        assert await board.command(7, 13) == 1
        assert await board.receive() == status
        assert model.receive() == status
