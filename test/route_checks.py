# SPDX-License-Identifier: Apache-2.0
"""Revision 5 FIFO routing tests, using only the external chip interface."""
import os

import cocotb
from cocotb.task import bridge, resume
from test import Board, EXAMPLES, Program, pattern, uart_rx
from tools.host import Emulator, FAULT, RX_VALID, TX_READY


@cocotb.test()
async def uart_to_spi_bridge(dut):
    """No host commands or loopback wires between the first and last bytes."""
    b = Board(dut)
    await b.reset(1)
    port = [0, 0]

    @resume
    async def delay(us):
        dut.ui_in.value = port[0]
        await b.cycles(4 * us)
        port[1] = b.host

    @bridge
    def configure(rx):
        h = Emulator(lambda x: port.__setitem__(0, x), lambda: port[1], delay)
        h.req = b.req
        h.load(0, rx.image())
        h.load(1, EXAMPLES["bridge_spi_tx"]().image())
        assert h.fifo_routes() == 0
        h.set_fifo_route(0)
        assert h.fifo_routes() == 1
        assert not h.send(1, 0xA5)
        assert h.receive(0) is None
        h.start_both()
        return h.req

    values = bytes((73*i + 53) & 255 for i in range(256))

    async def transmit(period):
        for byte in values:
            for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
                dut.uio_in.value = bit
                await b.cycles(period)

    rates = [2_000_000]
    if os.environ.get("BRIDGE_SWEEP") == "1":
        rates.extend([1_000_000, 500_000, 250_000])
    for baud in rates:
        rx = EXAMPLES["bridge_uart_rx"]() if baud == 2_000_000 else uart_rx(baud)
        b.req = await configure(rx)
        assert b.oe == 0xB0 and b.out == 0x80
        period = 60_000_000 // baud
        task = cocotb.start_soon(transmit(period))
        received = bytearray()
        # Sample all outputs each core clock. Mode 0 must have eight rising
        # edges per CS, six clocks per half, and stable MOSI at each rise.
        prev = 8
        for tick in range(len(values)*10*period + 160):
            await b.cycles()
            assert b.oe == 0xB0 and b.host & 0x30 == 0x30
            pins = b.out >> 4
            if pins & 8:
                assert not pins & 1
                if not prev & 8:
                    assert bits == 8 and tick - edge == 6
                    received.append(word)
            elif prev & 8:
                assert not pins & 1
                bits = word = 0
                edge = tick
            elif (prev ^ pins) & 1:
                assert tick - edge == 6
                edge = tick
                if pins & 1:
                    assert (pins ^ prev) & 2 == 0
                    word = (word << 1) | ((pins >> 1) & 1)
                    bits += 1
            prev = pins
        await task
        assert prev & 8 and received == values, (baud, len(received))
        for lane in range(2):
            assert await b.command(0, lane) == (TX_READY if lane == 0 else 0)
            assert await b.command(7, 12) == await b.command(7, 13) == 0
            await b.command(1, 2)
        dut._log.info("UART %d baud -> SPI 5 MHz: %d ordered bytes", baud, len(received))


@cocotb.test()
async def route_ownership_and_stop(dut):
    """Reconfiguration, nibble ownership and STOP precisely at a transfer."""
    b = Board(dut)
    await b.reset()
    assert await b.command(1, 15) == 0
    src = Program()
    src.emit("pins", pattern("---1"))
    for _ in range(8):
        src.emit(sample=("msb", 0), op="push")
    src.emit(op="halt")
    sink = Program()
    sink.emit("pins", pattern("---1"), hit=0)
    await b.load(0, src)
    await b.load(1, sink)
    await b.command(3, 0xB)
    await b.command(0, 0)
    await b.command(1, 13, reject=True)  # pending low TX nibble on lane 1
    assert await b.command(1, 15) == 0
    await b.command(0, 1)
    await b.command(4, 0xA)
    assert await b.command(7, 12) == 1
    await b.command(0, 0)
    await b.command(1, 13)
    await b.command(1, 1)  # destination stopped, so no movement
    await b.command(1, 14, reject=True)
    dut.uio_in.value = 1
    await b.cycles(15)
    dut.uio_in.value = 0
    assert await b.command(7, 13) == 8
    assert (await b.command(7) & RX_VALID) == 0
    await b.command(5, reject=True)
    await b.command(6, reject=True)
    await b.enqueue(0x7F)  # source TX remains host-owned
    await b.command(0, 1)
    assert await b.command(7, 12) == 1
    assert (await b.command(7) & TX_READY) == 0
    await b.command(3, 0, reject=True)
    await b.command(4, 0, reject=True)
    await b.command(1, 3)
    await b.command(1, 2)  # three moves, none on the fourth (STOP) edge
    assert await b.command(7, 12) == 4
    assert await b.command(1, 15) == 1
    await b.command(0, 0)
    assert await b.command(7, 13) == 5
    await b.command(1, 2)
    await b.command(1, 14)
    assert await b.receive() == 1
    await b.command(1, 13)
    await b.command(0, 1)
    await b.command(1, 0)  # clearing either endpoint disconnects both
    assert await b.command(1, 15) == 0
    await b.command(0, 0)
    assert await b.command(7, 13) == 4
    await b.command(1, 13)
    dut.ena.value = 0
    await b.cycles(2)
    dut.ui_in.value = b.req = 0
    dut.ena.value = 1
    assert await b.command(1, 15) == 0


@cocotb.test()
async def route_backpressure(dut):
    """Fill both queues, stall a packet drain, then release the consumer."""
    b = Board(dut)
    await b.reset()
    data = bytes(range(0xA0, 0xB0))
    src = Program()
    for offset in range(0, len(data), 4):
        src.store_packet(512 + offset, data[offset:offset+4])
    src.drain_packet(512, len(data))
    src.label("wait")
    src.emit("pins", pattern("---1"), hit="wait")
    dst = Program()
    dst.emit("pins", pattern("---1"))
    dst.label("next")
    dst.emit("tx", op="pull")
    for _ in range(8):
        dst.emit(send=("msb", 1))
    dst.emit(pins="--z-", hit="next")
    await b.load(1, src)
    await b.load(0, dst)
    prefix = bytes(range(8))
    for byte in prefix:
        await b.enqueue(byte)
    await b.command(0, 1)
    await b.command(1, 13)
    await b.command(1, 3)
    await b.cycles(100)
    assert await b.command(1, 15) == 2
    assert await b.command(7, 13) == 8
    assert await b.command(1, 12) & 8
    await b.command(0, 0)
    assert await b.command(7, 12) == 8
    dut.uio_in.value = 1
    for expected in prefix + data:
        await b.until(lambda: b.oe == 2, 12)
        word = 0
        for _ in range(8):
            assert b.oe == 2
            word = (word << 1) | (b.out >> 1)
            await b.cycles()
        assert word == expected and b.oe == 0
    assert await b.command(7, 12) == 0
    await b.command(0, 1)
    assert await b.command(7, 13) == 0
    assert b.host & 0x30 == 0x30


@cocotb.test()
async def route_overflow_and_recovery(dut):
    """An unthrottled producer faults on byte 17. The first 16 remain intact."""
    b = Board(dut)
    await b.reset(1)
    src = Program()
    src.emit(sample=("msb", 0), op="push", hit=0)
    dst = Program()
    dst.emit("pins", pattern("---1"))
    dst.label("read")
    dst.emit("tx", op="pull")
    dst.emit(send=("lsb", 1))
    dst.emit(pins="--z-", hit="read")
    await b.load(0, src)
    await b.load(1, dst)
    await b.command(0, 0)
    await b.command(1, 13)
    await b.command(1, 3)
    await b.cycles(16)
    assert b.host & 0x30 == 0x30
    await b.cycles()
    assert b.host & 0x30 == 0x20
    assert await b.command(7) & FAULT
    assert await b.command(7, 13) == 8
    await b.command(0, 1)
    assert await b.command(7, 12) == 8
    await b.command(1, 2)
    await b.command(0, 0)
    await b.command(1, 14)
    for _ in range(8):
        assert await b.receive() == 1
    await b.command(0, 1)
    dut.uio_in.value = 0x10
    await b.command(1, 1)
    for _ in range(8):
        await b.until(lambda: b.oe == 0x20, 6)
        assert b.out == 0x20
        await b.cycles()
    assert await b.command(7, 12) == 0


@cocotb.test()
async def route_both_directions(dut):
    """Concurrent packet drains and fills transfer two distinct byte streams."""
    b = Board(dut)
    await b.reset()
    payloads = (b"abcdEFGH", b"4321WXYZ")
    for lane in range(2):
        p = Program()
        p.store_packet(512, payloads[lane][:4])
        p.store_packet(516, payloads[lane][4:])
        p.drain_packet(512, 8)
        p.fill_packet(520, 8)
        for i, value in enumerate(payloads[1-lane]):
            p.read_packet(520+i)
            p.emit("byte", 0xFF00 | value, miss="bad")
        p.label("ok")
        p.emit(pins="---1", hit="ok")
        p.label("bad")
        p.emit(op="halt")
        await b.load(lane, p)
    for lane in range(2):
        await b.command(0, lane)
        await b.command(1, 13)
    assert await b.command(1, 14) == 3
    assert await b.command(1, 13) == 1
    assert await b.command(1, 15) == 3
    await b.command(1, 3)
    await b.until(lambda: b.out == 0x11, 300)
    for lane in range(2):
        assert await b.command(0, lane) == 0
        assert await b.command(7, 12) == await b.command(7, 13) == 0
    assert b.host & 0x30 == 0x30
    dut.rst_n.value = 0
    await b.cycles(2)
    dut.ui_in.value = b.req = 0
    dut.rst_n.value = 1
    assert await b.command(1, 15) == 0
