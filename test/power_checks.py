# SPDX-License-Identifier: Apache-2.0
"""RTL instrumentation. Physical gate checks run independently on the netlist."""
import cocotb
from cocotb.triggers import RisingEdge
from test import Board, EXAMPLES, Program, pattern


@cocotb.test()
async def gated_activity(dut):
    b = Board(dut)
    await b.reset()
    ch = dut.user_project.lane0
    nets = [ch.loader_clk, ch.txq.store_clk, ch.rxq.store_clk, ch.context_clk,
            ch.exec_clk, ch.timing_clk]
    counts = [0] * len(nets)

    async def monitor(i):
        while True:
            await RisingEdge(nets[i])
            counts[i] += 1

    monitors = [cocotb.start_soon(monitor(i)) for i in range(len(nets))]
    p = EXAMPLES["spi_mode0"]()
    await b.load(0, p)
    assert counts[0] == 1 + 16 * len(p.rows)
    initial = counts.copy()
    await b.cycles(128)
    assert counts == initial, "stopped channel clocked"
    await b.command(1, 1)
    await b.cycles(3)
    initial = counts.copy()
    for _ in range(64):
        assert int(ch.sram.A_MEN.value) == int(ch.sram.A_REN.value) == 0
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
        reads += int(ch.sram.A_REN.value)
        await b.cycles()
    assert reads == 1 + 3*3  # idle setup plus pull, descriptor and push per byte
    assert counts[:3] == [1 + 16 * len(p.rows), 2, 2]
    # One setup, then pull + issue + 16 SCK edges + push per byte.
    assert counts[4] - initial[4] == 1 + 3*19
    # Each byte has one issue, 96 phase clocks and a six-clock timed row.
    assert counts[5] - initial[5] == 3*103
    assert await b.command(7, 13) == 3
    await b.command(1, 0)
    assert counts[0] == 2 + 16 * len(p.rows)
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
    p = Program()
    p.watch(timeout=1024, on_timeout="expired")
    p.emit("pins", pattern("1---"), op="cmp", hit=1)
    p.label("expired")
    p.emit("tx", hit=2)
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
    p = Program()
    p.watch(abort=pattern("1---"), on_abort="abort")
    p.emit("tx", hit=1)
    p.label("abort")
    p.emit("tx", hit=2)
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
