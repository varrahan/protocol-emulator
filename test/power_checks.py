# SPDX-License-Identifier: Apache-2.0
"""RTL instrumentation. Physical gate checks run independently on the netlist."""
import cocotb
from cocotb.triggers import RisingEdge
from test import Board, EXAMPLES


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

