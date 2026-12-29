# SPDX-License-Identifier: Apache-2.0
"""RTL instrumentation. Physical gate checks run independently on the netlist."""
import cocotb
from cocotb.triggers import RisingEdge
from test import Board, library_example


def storage_clocks(q):
    if hasattr(q, "store_clk"):
        return [q.store_clk]
    return [q.bank[i].write_clk for i in range(int(q.BANKS.value))]


@cocotb.test()
async def gated_activity(dut):
    b = Board(dut)
    await b.reset()
    ch = dut.user_project.lane0
    nets = [[ch.loader_clk], storage_clocks(ch.txq),
            storage_clocks(ch.rxq), [ch.context_clk],
            [ch.exec_clk], [ch.timing_clk]]
    counts = [0] * len(nets)

    async def monitor(i, net):
        while True:
            await RisingEdge(net)
            counts[i] += 1

    monitors = [cocotb.start_soon(monitor(i, net))
                for i, clocks in enumerate(nets) for net in clocks]
    p = library_example("spi_mode0")
    nibbles = 2 * len(p.image())
    await b.load(0, p)
    assert counts[0] == 1 + nibbles
    initial = counts.copy()
    await b.cycles(128)
    assert counts == initial, "stopped channel clocked"
    await b.command(1, 1)
    await b.cycles(3)
    initial = counts.copy()
    for _ in range(64):
        assert int(ch.enable_lo.value) == int(ch.enable_hi.value) == 0
        await b.cycles()
    assert counts == initial, "empty TX predicate clocked"
    await b.command(1, 2)
    initial = counts.copy()
    assert await b.command(7, 12) == 0
    assert counts == initial, "status read woke a stopped channel"
    for byte in (0xAA, 0xCC, 0xFF):
        await b.enqueue(byte)
    assert counts[4] - initial[4] == 6  # two accepted nibbles per byte
    assert counts[5] == initial[5]
    assert counts[1:3] == [2, 0]  # first byte bypasses the ring
    await b.command(1, 1)
    initial = counts.copy()
    reads = 0
    for _ in range(1 + 3*104):
        assert ch.enable_lo.value == ch.enable_hi.value
        reads += int(ch.enable_lo.value) & int(ch.sram_lo.A_REN.value)
        await b.cycles()
    assert reads == 1 + 3*3  # idle setup plus pull, descriptor and push per byte
    assert counts[:3] == [1 + nibbles, 2, 2]
    # One setup, then pull + issue + 16 SCK edges + push per byte.
    assert counts[4] - initial[4] == 1 + 3*19
    # Each byte has one issue, 96 phase clocks and a six-clock timed row.
    assert counts[5] - initial[5] == 3*103
    assert await b.command(7, 13) == 3
    await b.command(1, 0)
    assert counts[0] == 2 + nibbles
    for task in monitors:
        task.cancel()


@cocotb.test()
async def watchdog_activity(dut):
    """Count actual gated edges while the rule and capture banks sleep."""
    b = Board(dut)
    await b.reset()
    ch = dut.user_project.lane0
    clocks = (ch.watchdog_clk, ch.context_clk, ch.exec_clk)
    counts = [0] * len(clocks)

    async def monitor(i):
        while True:
            await RisingEdge(clocks[i])
            counts[i] += 1

    tasks = [cocotb.start_soon(monitor(i)) for i in range(len(clocks))]
    p = [
        "watch timeout=1024 on_timeout=expired",
        "cmp R0 when=pins:1--- hit=1",
        "expired: nop when=tx hit=2",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    await b.cycles()
    assert int(ch.remaining.value) == 1024
    counts[:] = [0, 0, 0]
    await b.cycles(1023)
    assert counts == [1023, 0, 0]
    assert int(ch.remaining.value) == 1
    await b.cycles()
    assert counts == [1024, 1, 1]
    assert int(ch.remaining.value) == 0 and int(ch.cause.value) == 2
    await b.cycles(64)
    assert counts == [1024, 1, 1]

    # A pin-only WATCH relies on the always-running input synchronizer.
    p = [
        "watch abort=1--- on_abort=abort",
        "nop when=tx hit=1",
        "abort: nop when=tx hit=2",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    counts[:] = [0, 0, 0]
    await b.cycles(128)
    assert counts == [0, 1, 1]  # only the WATCH instruction
    dut.uio_in.value = 8
    await b.cycles(3)
    assert counts == [0, 2, 2]
    assert int(ch.cause.value) == 1
    for task in tasks:
        task.cancel()


@cocotb.test()
async def interface_clock_activity(dut):
    """Keep both synchronizers live and sample each changed pin vector once."""
    b = Board(dut)
    await b.reset()
    top = dut.user_project
    pulses = 0

    async def monitor():
        nonlocal pulses
        while True:
            await RisingEdge(top.interface_clk)
            pulses += 1

    task = cocotb.start_soon(monitor())
    try:
        await b.load(0, library_example("spi_mode0"))
        before = pulses
        dut.uio_in.value = 0x5a
        await b.cycles(8)
        assert int(top.pin_sync.value) == 0x5a
        assert int(top.pin_prev.value) == 0 and pulses == before
        await b.command(1, 1)
        assert int(top.pin_prev.value) == 0x5a and pulses == before + 1
        await b.cycles(64)
        assert pulses == before + 1
        # The unconfigured TX wait ignores changes on both lanes. A debug
        # request wakes history and still returns the live input sample.
        dut.uio_in.value = 0xa5
        await b.cycles(8)
        assert int(top.pin_prev.value) == 0x5a and pulses == before + 1
        assert await b.command(7, 3) == 5
        assert int(top.pin_prev.value) == 0xa5
        await b.command(1, 2)
        for lane in range(2):
            await b.load(lane, library_example("spi_mode0"))
            await b.command(0, 7)
            await b.command(0, 11)
        dut.uio_in.value = 0x5a
        await b.command(1, 3)
        await b.cycles(8)
        # Explicitly wake on every pin, including a single-cycle pulse.
        history = [0x5a] * 3
        for value in (0x5b, 0x5a, 0xa5, 0x25, 0x25, 0x25, 0x25):
            prior = pulses
            dut.uio_in.value = value
            await b.cycles()
            assert pulses == prior + (history[-2] != history[-3])
            history.append(value)
            assert int(top.pin_sync.value) == history[-2]
            assert int(top.pin_prev.value) == history[-3]
        before = pulses
        assert await b.command(7, 15) == 6
        await b.command(1, 2)
        await b.cycles(16)
        assert pulses == before + 2
        dut.rst_n.value = 0
        await b.cycles(2)
        assert pulses == before + 4 and int(top.pin_prev.value) == 0
    finally:
        task.cancel()


@cocotb.test()
async def shared_clock_activity(dut):
    """Only a request or reset may pulse the core clock when both lanes stop."""
    b = Board(dut)
    await b.reset()
    pulses = 0

    async def monitor():
        nonlocal pulses
        while True:
            await RisingEdge(dut.user_project.core_clk)
            pulses += 1

    task = cocotb.start_soon(monitor())
    for _ in range(16):
        dut.uio_in.value = 0xff
        dut.ui_in.value = 0x7f
        await b.cycles(3)
        dut.uio_in.value = 0
        dut.ui_in.value = 0
        await b.cycles(3)
    assert pulses == 0
    assert await b.command(7, 15) == 6
    assert pulses == 1
    await b.command(1, 1, reject=True)
    await b.cycles(16)
    assert pulses == 2

    # One setup action, then one stable miss before parking the tree.
    await b.load(1, library_example("spi_mode0"))
    await b.command(1, 1)
    before = pulses
    await b.cycles(64)
    assert pulses == before + 2
    await b.command(1, 2)
    before = pulses
    await b.cycles(64)
    assert pulses == before
    dut.rst_n.value = 0
    await b.cycles(2)
    assert pulses == before + 2
    task.cancel()


@cocotb.test()
async def masked_clock_activity(dut):
    """Ignore unrelated transitions and honor every programmed wake bit."""
    b = Board(dut)
    await b.reset()
    top = dut.user_project
    pulses = 0

    async def count():
        nonlocal pulses
        while True:
            await RisingEdge(top.core_clk)
            pulses += 1

    task = cocotb.start_soon(count())
    try:
        for lane in (0, 1):
            await b.load(lane, ["nop when=tx hit=0"])
            for mask in range(16):
                await b.command(0, 4 | (mask & 3))
                await b.command(0, 8 | (mask >> 2))
                await b.command(1, 1)
                await b.cycles(8)
                for pin in range(8):
                    before = pulses
                    dut.uio_in.value = 1 << pin
                    await b.cycles(6)
                    dut.uio_in.value = 0
                    await b.cycles(6)
                    expected = 4 if (mask << (4 * lane)) & (1 << pin) else 0
                    assert pulses - before == expected, (lane, mask, pin)
                await b.command(1, 2)
        await b.load(0, library_example("uart_rx"))
        dut.uio_in.value = 1
        await b.command(1, 1)
        await b.cycles(8)
        before = pulses
        for i in range(512):
            dut.uio_in.value = 1 | ((i & 1) << 7)
            await b.cycles()
        assert pulses == before
    finally:
        task.cancel()


@cocotb.test()
async def packet_clock_isolation(dut):
    """Clock only the selected lane's packet block while it moves data."""
    b = Board(dut)
    await b.reset()
    ticks = [0, 0, 0]

    async def track(pin, lane):
        while True:
            await RisingEdge(pin)
            ticks[lane] += 1

    top = dut.user_project
    watchers = [cocotb.start_soon(track(ch.packet_clk, i))
                for i, ch in enumerate((top.lane0, top.lane1))]
    watchers.append(cocotb.start_soon(track(top.lane0.stream.count_clk, 2)))
    p = [
        "nop when=after:120",
        "link mode=nrz period=5",
        "store_packet address=2012 data=64617461",
        "send_packet address=2012 length=4",
        "halt",
    ]
    await b.load(0, p)
    await b.command(1, 1)
    before = ticks.copy()
    await b.cycles(100)
    assert ticks==before
    await b.until(lambda: not b.host & 16, 240)
    assert ticks[0]-before[0] >= 160 and ticks[1]==before[1]
    # Clear on the three descriptor decodes, then count four complete bytes.
    assert ticks[2]-before[2] == 7
    idle = ticks.copy()
    await b.command(1, 9)
    await b.cycles(50)
    assert ticks==idle
    for task in watchers:
        task.cancel()


@cocotb.test()
async def fifo_bank_clocks(dut):
    """Check bank edges and data through both FIFOs, including bypass, wrap and clear."""
    b = Board(dut)
    await b.reset()
    for lane, ch in enumerate((dut.user_project.lane0, dut.user_project.lane1)):
        await b.load(lane, library_example("spi_mode0"))
        tx, rx = [], []
        tx_clks, rx_clks = storage_clocks(ch.txq), storage_clocks(ch.rxq)
        banks = len(tx_clks)
        assert banks in (1, 2, 4) and len(rx_clks) == banks
        words = 8 // banks
        written = {}

        async def record(net, index, events):
            while True:
                await RisingEdge(net)
                events.append(index)

        monitors = [cocotb.start_soon(record(clk, i, events))
                    for clocks, events in ((tx_clks, tx), (rx_clks, rx))
                    for i, clk in enumerate(clocks)]
        expected = []
        for batch in range(2):
            for i in range(8):
                await b.enqueue(i + 16*batch)
                if i:  # The first byte goes directly into front.
                    addr = len(expected) % 8
                    expected.append(addr // words)
                    written[addr] = i + 16*batch
                # Other bytes on the same clock edge must keep their data.
                for addr, value in written.items():
                    if banks == 1:
                        byte = ch.txq.data[addr]
                    else:
                        byte = ch.txq.bank[addr // words].word[addr % words].value
                    assert int(byte.value) == value
                assert tx == expected
            await b.command(1, 1)
            # Wire each channel's MOSI to its own MISO. Distinct bytes
            # expose accidental overwrites in either direction.
            for _ in range(880):
                dut.uio_in.value = (b.out & 0x22) << 1
                await b.cycles()
            await b.command(1, 2)
            assert tx == rx == expected
            for i in range(8):
                assert await b.receive() == i + 16*batch
        await b.command(1, 0)
        assert tx == rx == expected
        for task in monitors:
            task.cancel()
