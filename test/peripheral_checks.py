# SPDX-License-Identifier: Apache-2.0
"""Black-box tests, shared between RTL and functional gates."""
import cocotb
from test import Board, BuiltProgram
from tools.sensor_model import CASES, Sensor


@cocotb.test()
async def sensor_recovery(dut):
    """Drive the compiled tree through the host. Assert exactly one SPI frame."""
    b = Board(dut)
    await b.reset(3)
    await b.load(1, BuiltProgram("bridge_spi_tx"))
    await b.load(0, BuiltProgram("sensor"))
    await b.command(1, 13)
    for case, (value, attempts) in CASES.items():
        sensor = Sensor(case)
        dut.uio_in.value = sensor.old
        await b.command(1, 3)
        spi = []
        prev = 8
        for tick in range(22100):
            dut.uio_in.value = sensor.resolve(b.oe, b.out)
            pins = b.out >> 4 if tick else 8
            if not pins & 8 and pins & 1 and not prev & 1:
                spi.append((pins >> 1) & 1)
            if pins & 8 and not prev & 8:
                break
            prev = pins
            await b.cycles()
        assert spi == [int(bit) for bit in f"{value:08b}"], (case, spi)
        assert sensor.attempts == attempts and not sensor.stretch
        assert sensor.stops == attempts + int(case == "recover")
        assert sensor.pulses == {"recover": 4, "sda_low": 18}.get(case, 0)
        assert b.oe == 0xb0 and b.host & 0x30 == 0x20
        assert await b.command(7) & 12 == 4
        assert await b.command(7, 13) == 0
        await b.command(0, 1)
        assert await b.command(7, 12) == 0
        await b.command(1, 2)
        await b.command(0, 0)


def profile(call):
    from pec import assemble, compile_protocol
    return assemble(compile_protocol(f"protocol T {{ clock 60MHz; use {call}; }}").assembly)


@cocotb.test()
async def register_pair(dut):
    """Tie the lanes' open-drain pins. No behavioral target in the loop."""
    b = Board(dut)
    await b.reset(0x33)
    for controller, expected in (
        (BuiltProgram("i2c_read", "stdlib"), [0, 0x42]),
        (profile("i2c.read(register=2, length=4, rate=100kHz)"), [0, 0xab, 0xcd, 0, 0x42]),
        (profile("i2c.read(address=0x51)"), [1]),
        (profile("i2c.read(register=4)"), [1]),
        (profile("i2c.read(timeout=10us)"), [2]),
        (BuiltProgram("sensor"), [0x42]),
    ):
        await b.load(1, BuiltProgram("i2c_target", "stdlib"))
        await b.load(0, controller)
        await b.command(1, 3)
        for tick in range(62000):
            assert b.out & b.oe == 0 and not b.oe & 0xcc
            bus = ~(b.oe | (b.oe >> 4)) & 3
            dut.uio_in.value = bus * 17
            if not b.host & 0x10:
                break
            await b.cycles()
        assert b.host & 0x30 == 0x20 and await b.command(7) & 12 == 4
        result = [await b.receive() for _ in range(await b.command(7, 13))]
        assert result == expected, (result, expected, tick)
        await b.command(0, 1)
        await b.command(1, 2)
        dut.uio_in.value = 0x33


@cocotb.test()
async def target_write_and_read(dut):
    """Independent controller writes persistent registers and reads them back."""
    b = Board(dut)
    await b.reset(3)
    await b.load(0, BuiltProgram("i2c_target", "stdlib"))
    await b.command(1, 1)

    async def level(scl, sda):
        dut.uio_in.value = (scl + (sda << 1)) & ~b.oe
        await b.cycles(28)
        assert b.oe in (0, 2) and not b.out
        bus = (scl + (sda << 1)) & ~b.oe
        dut.uio_in.value = bus
        await b.cycles(52)
        return bus >> 1

    async def bit(x):
        await level(0, x)
        return await level(1, x)

    async def write(x):
        for i in reversed(range(8)):
            assert await bit((x >> i) & 1) == (x >> i) & 1
        assert await bit(1) == 0

    await level(1, 1)
    await level(1, 0)
    for byte in (0xa0, 2, 0x73, 0x28):
        await write(byte)
    await level(0, 0)
    await level(1, 0)
    await level(1, 1)
    await level(1, 0)
    await write(0xa0)
    await write(2)
    await level(0, 1)
    await level(1, 1)
    await level(1, 0)
    await write(0xa1)
    for expected, nack in ((0x73, 0), (0x28, 1)):
        byte = 0
        for _ in range(8):
            byte = byte*2 + await bit(1)
        assert byte == expected
        await bit(nack)
    await level(0, 0)
    await level(1, 0)
    await level(1, 1)
    assert not b.oe


@cocotb.test()
async def jtag_idcode(dut):
    b = Board(dut)
    await b.reset()
    await b.load(0, BuiltProgram("jtag_idcode", "stdlib"))
    for identity in (0x4ba00477, 0x89abcdef):
        await b.command(1, 1)
        rises, prev, tdo = [], 0, 0
        for tick in range(2700):
            if not b.host & 0x10:
                break
            if tick:
                assert b.oe == 7 and not b.out & 4
            if b.out & 1 and not prev:
                rises.append((tick, b.out >> 1 & 1))
            if prev and not b.out & 1 and 9 <= len(rises) < 41:
                tdo = (identity >> (len(rises)-9)) & 1
            dut.uio_in.value = tdo << 3
            prev = b.out & 1
            await b.cycles()
        assert [t for _, t in rises] == [1]*5 + [0,1,0,0] + [0]*31 + [1,1,0]
        assert all(y[0]-x[0] == 60 for x,y in zip(rises, rises[1:]))
        assert bytes([await b.receive() for _ in range(4)]) == identity.to_bytes(4, "little")
        assert not b.oe and await b.command(7) & 12 == 4


def can_frame(identifier, payload):
    # Independent polynomial long division, then ISO base-frame stuffing.
    body = f"0{identifier:011b}000{len(payload):04b}" + "".join(f"{b:08b}" for b in payload)
    remainder = int(body, 2) << 15
    while remainder.bit_length() >= 16:
        remainder ^= 0xc599 << (remainder.bit_length()-16)
    frame = ""
    for bit in body + f"{remainder:015b}":
        frame += bit
        if frame.endswith(bit*5):
            frame += "1" if bit == "0" else "0"
    return frame + "1"  # through CRC delimiter


@cocotb.test()
async def can_arbitration(dut):
    b = Board(dut)
    await b.reset(2)
    for program, identifier, payload in (
        (BuiltProgram("can_tx", "stdlib"), 0x123, bytes.fromhex("00ff5a")),
        (profile("can.tx(id=0x055, length=8, data=0xffff000000ffffff)"),
         0x055, bytes.fromhex("ffff000000ffffff")),
    ):
        await b.load(0, program)
        for result in (0, 1, 2):
            frame = can_frame(identifier, payload)
            await b.command(1, 1)
            await b.until(lambda: b.oe == 1 and b.out == 0, 1400)
            # Both IDs start with dominant bits. Stuffing inserts a recessive
            # bit after the fifth zero. It is not part of the identifier.
            lose = frame.index("1", 6 if identifier == 0x055 else 0)
            for i, bit in enumerate(frame + "1"*12):
                assert b.oe == 1 and b.out == int(bit), (i, b.out, bit)
                collision = result == 2 and i == lose
                dominant = collision or (i == len(frame) and result == 0)
                dut.uio_in.value = 0 if dominant else int(bit)*2
                await b.cycles(95)
                if collision:
                    assert b.oe == 0, "arbitration loss must release TX before next bit"
                    break
                assert b.oe == 1 and b.out == int(bit)
                await b.cycles(25)
            dut.uio_in.value = 2
            await b.until(lambda: not b.host & 0x10, 30)
            assert not b.oe and await b.command(7) & 12 == 4
            assert await b.receive() == result


@cocotb.test()
async def sensor_single_wire(dut):
    """Reprogram only the second lane. Decode all result classes on one wire."""
    b = Board(dut)
    await b.reset(3)
    await b.load(1, BuiltProgram("status_wire"))
    await b.load(0, BuiltProgram("sensor"))
    await b.command(1, 13)
    for case in ("retry", "read_nack", "bad_id", "scl_low"):
        sensor = Sensor(case)
        dut.uio_in.value = sensor.old
        await b.command(1, 3)
        edges = []
        last = 0
        for tick in range(22500):
            dut.uio_in.value = sensor.resolve(b.oe, b.out)
            if tick:
                assert b.oe & 0xf0 == 0x10
            if b.out != last:
                edges.append(tick)
            last = b.out
            if edges and tick > edges[0]+330:
                break
            await b.cycles()
        expected = [0, 48]
        for i, bit in enumerate(f"{CASES[case][0]:08b}"):
            start = 64 + 32*i
            expected.extend([start, start+8])
            if bit == '1':
                expected.extend([start+16, start+24])
        assert edges and [t-edges[0] for t in edges] == expected
        assert not b.oe & 3 and await b.command(7) & 12 == 4
        await b.command(0, 1)
        await b.command(1, 2)
        await b.command(0, 0)
