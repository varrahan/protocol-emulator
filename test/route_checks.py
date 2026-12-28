# SPDX-License-Identifier: Apache-2.0
"""Revision 5 FIFO routing tests, using only the external chip interface."""
import os

import cocotb
from cocotb.task import bridge, resume
from test import Board, BuiltProgram
from pec import assemble, compile_protocol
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
        h.load(0, rx)
        h.load(1, BuiltProgram("bridge_spi_tx").image())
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
        if baud == 2_000_000:
            rx = BuiltProgram("bridge_uart_rx").image()
        else:
            source = f"protocol Rx {{ clock 60MHz; use uart.rx(baud={baud}, pin=P0); }}"
            rx = assemble(compile_protocol(source).assembly)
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
async def tree_timeout_to_spi(dut):
    """Route the I²C fallback result to SPI on the source lane's HALT edge."""
    b = Board(dut)
    await b.reset(2)  # SDA pulled up, target holds SCL low.
    await b.load(1, BuiltProgram("bridge_spi_tx"))
    await b.load(0, BuiltProgram("i2c_tree"))
    await b.enqueue(0x42)
    await b.command(1, 13)  # RX0 -> TX1
    await b.command(1, 3)
    # Both programs run without host intervention. The receiver must be
    # able to finish the transmitted byte after the I²C tree has halted.
    await b.until(lambda: b.oe == 0xb0 and not (b.out & 0x80), 2100)
    assert b.host & 0x30 == 0x20  # Only channel 1 is still running.
    bits = []
    previous = b.out
    for _ in range(110):
        await b.cycles()
        assert b.oe == 0xb0
        if b.out & 0x80:
            break
        if b.out & 0x10 and not previous & 0x10:
            bits.append((b.out >> 5) & 1)
        previous = b.out
    assert b.out & 0x80 and bits == [0, 0, 0, 0, 0, 0, 1, 0]
    assert await b.command(7, 0) & 12 == 4
    assert await b.command(7, 14) == 2
    for lane in (0, 1):
        await b.command(0, lane)
        assert await b.command(7, 12) == await b.command(7, 13) == 0


@cocotb.test()
async def route_ownership_and_stop(dut):
    """Reconfiguration, nibble ownership and STOP precisely at a transfer."""
    b = Board(dut)
    await b.reset()
    assert await b.command(1, 15) == 0
    src = ["wait pins:---1"] + ["push sample=msb:P0"] * 8 + ["halt"]
    sink = ["wait pins:---1 hit=0"]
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
    src = [f"store_packet address={512+i} data={data[i:i+4].hex()}"
           for i in range(0, len(data), 4)]
    src += [f"drain_packet address=512 length={len(data)}", "idle: wait pins:---1 hit=idle"]
    dst = (["wait pins:---1", "next: pull when=tx"] + ["nop send=msb:P1"] * 8
           + ["nop pins=--z- hit=next"])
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
    src = ["push sample=msb:P0 hit=0"]
    dst = ["wait pins:---1", "read: pull when=tx", "nop send=lsb:P1", "nop pins=--z- hit=read"]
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
        p = [f"store_packet address=512 data={payloads[lane][:4].hex()}",
             f"store_packet address=516 data={payloads[lane][4:].hex()}",
             "drain_packet address=512 length=8", "fill_packet address=520 length=8"]
        for i, value in enumerate(payloads[1-lane]):
            p += [f"read_packet address={520+i}", f"nop when=byte:{value} miss=bad"]
        p += ["ok: nop pins=---1 hit=ok", "bad: halt"]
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
