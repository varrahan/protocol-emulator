# SPDX-License-Identifier: Apache-2.0
"""Capture checked RTL traces for the offline lab. Run with make lab-capture."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cocotb
from test import Board
from packet_checks import (ACK, DATA0, DATA1, IN, LOCAL, REMOTE, SETUP,
                           bits, ethernet, expect_wave, token, usb)
from tools.sensor_model import CASES, Sensor
from tools.debugger import Image

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
OUTPUT = Path("output/lab")
PROGRAMS = {}


def program(name, file, old=None, new=None):
    src = (EXAMPLES / file).read_text()
    if old:
        assert src.count(old) == 1
        src = src.replace(old, new)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / Path(file).name
        path.write_text(src)
        image = Image(path)
    assert image.hz == 60_000_000
    PROGRAMS[name] = dict(file=path.name, source=src,
                          rows=[row[:2] for row in image.listing])
    return image.data


class Capture(Board):
    """Record resolved wire levels and both hardware PCs on falling edges."""
    active = False

    def begin(self, pins):
        self.pins = pins
        self.tick = 0
        self.streams = [[] for _ in range(2 + len(pins))]
        self.marks = []
        self.active = True

    def mark(self, label):
        self.marks.append([self.tick, label])

    async def cycles(self, n=1):
        if not self.active:
            return await super().cycles(n)
        d = self.dut.user_project
        for _ in range(n):
            await super().cycles()
            bus = (int(self.dut.uio_in.value) & ~self.oe) | (self.out & self.oe)
            levels = [int(d.lane0.pc.value), int(d.lane1.pc.value)]
            for bit in self.pins.values():
                levels.append(((self.oe if bit >= 8 else bus) >> (bit % 8)) & 1)
            for data, value in zip(self.streams, levels):
                if not data or data[-1] != value:
                    data.extend([self.tick, value])
            self.tick += 1

    def save(self, name, lanes, result, detail):
        self.active = False
        assert all(0 <= tick < self.tick for tick, _ in self.marks)
        record = dict(lanes=lanes, pins=list(self.pins), streams=self.streams,
                      marks=self.marks, result=result, detail=detail, ticks=self.tick,
                      programs={key: PROGRAMS[key] for key in lanes})
        OUTPUT.mkdir(exist_ok=True, parents=True)
        (OUTPUT / (name + ".json")).write_text(json.dumps(record))

    async def stop(self):
        for lane in (0, 1):
            await self.command(0, lane)
            await self.command(1, 2)

    def spi(self):
        cs, clock, data = self.streams[-3:]
        assert cs[1] == cs[-1] == 1
        frames = []
        for start, end in zip(cs[2::4], cs[4::4]):
            rises = [t for t in clock[2::4] if start <= t < end]
            assert len(rises) == 8
            frames.append(sum(data[max(i for i in range(0, len(data), 2) if data[i] <= t)+1]
                              << (7-j) for j, t in enumerate(rises)))
        return frames


SPI = {"CS̅": 7, "SCLK": 4, "MOSI": 5}


@cocotb.test()
async def sensor(dut):
    b = Capture(dut)
    await b.reset(3)
    for output in ("spi", "wire"):
        await b.load(1, program(output, "bridge_spi_tx.asm" if output == "spi" else "status_wire.asm"))
        for count in (1, 2):
            key = f"sensor{count}"
            await b.load(0, program(key, "sensor.pe", "retry 2 tick", f"retry {count} tick"))
            await b.command(1, 13)
            for case in ("ok", "retry", "recover", "scl_low", "bad_id", "nack", "sda_low"):
                value = 0xe1 if case == "retry" and count == 1 else CASES[case][0]
                peer = Sensor(case)
                dut.uio_in.value = peer.old
                await b.command(1, 3)
                b.begin({"SCL": 0, "SDA": 1, **(SPI if output == "spi" else {"WIRE": 4})})
                b.mark("Acquire")
                start = None
                for _ in range(22200):
                    attempts = peer.attempts
                    dut.uio_in.value = peer.resolve(b.oe, b.out)
                    if attempts != peer.attempts:
                        b.mark("Address " + str(peer.attempts))
                    if start is None and b.tick and (b.out & 16 if output == "wire" else not b.out & 128):
                        start = b.tick
                        b.mark("Output")
                    await b.cycles()
                    if start is not None and b.tick >= start + (336 if output == "wire" else 112):
                        break
                assert start and not b.host & 16
                if output == "spi":
                    assert b.spi() == [value]
                else:
                    edges = b.streams[-1]
                    expected = [0, 0, start-1, 1, start+47, 0]
                    for i in range(8):
                        pos = start - 1 + 64 + 32*i
                        expected += [pos, 1, pos+8, 0]
                        if value & (128 >> i):
                            expected += [pos+16, 1, pos+24, 0]
                    assert edges == expected, (edges, expected)
                detail = f"{peer.attempts} address phase(s) · {peer.pulses} clear pulses" if peer.pulses else (
                    f"{count} × 180 µs deadline" if case == "scl_low" else
                    f"{peer.attempts} address phase" + ("s" if peer.attempts != 1 else ""))
                b.save(f"sensor-{count}-{output}-{case}", [key, output], f"0x{value:02X}", detail)
                await b.stop()
                dut.uio_in.value = 3


@cocotb.test()
async def bridge(dut):
    b = Capture(dut)
    await b.reset(1)
    await b.load(1, program("spi", "bridge_spi_tx.asm"))
    for rate in (2000000, 1000000, 500000):
        key = f"uart{rate}"
        await b.load(0, program(key, "bridge_uart_rx.pe", "2000000", str(rate)))
        await b.command(1, 13)
        for gap in (0, 240):
            await b.command(1, 3)
            await b.cycles(10)
            b.begin({"RX": 0, **SPI})
            values = [0x35, 0x7e, 0xc7]
            for i, byte in enumerate(values):
                if i:
                    await b.cycles(gap)
                b.mark(f"Byte {i+1}")
                for bit in [0] + [(byte >> j) & 1 for j in range(8)] + [1]:
                    dut.uio_in.value = bit
                    await b.cycles(60_000_000 // rate)
            await b.cycles(140)
            assert b.spi() == values
            b.mark("End")
            await b.cycles()
            b.save(f"uart-{rate}-{gap}", [key, "spi"], "35 7E C7", "3 frames · 5 MHz SPI")
            await b.stop()


@cocotb.test()
async def network(dut):
    b = Capture(dut)
    await b.reset()
    await b.load(0, program("reply", "stdlib/sni_reply.pe"))
    await b.load(1, program("match", "stdlib/sni_match.pe"))
    await b.command(1, 3)
    await b.cycles(100)

    async def cycle(rx):
        for pins in (rx << 4, (rx | 1) << 4, (rx << 4) | 1):
            dut.uio_in.value = pins
            await b.cycles(2)
            if pins & 16:
                sample = b.out, b.oe
        return sample

    for case in ("ping", "fcs", "drop"):
        payload = b"DROP" if case == "drop" else b"PING"
        request = bits(ethernet(LOCAL + REMOTE + b"\x88\xb5" + payload))
        if case == "fcs":
            request[-1] ^= 1
        b.begin({"CRS": 6, "RXD": 5, "TX_EN": 2, "TXD": 1})
        b.mark("Receive")
        for i, bit in enumerate(request):
            if i == len(request) - 32:
                b.mark("Check FCS")
            assert await cycle(4 | (bit << 1)) == (0, 0)
        reply = []
        for _ in range(730):
            out, oe = await cycle(0)
            if oe:
                assert oe == 6 and out & 4
                if not reply:
                    b.mark("Reply")
                reply.append((out >> 1) & 1)
        assert reply == (bits(ethernet(REMOTE + LOCAL + b"\x88\xb5PONG")) if case == "ping" else [])
        b.save("ether-" + case, ["reply", "match"], "PONG" if reply else "Silent",
               f"{len(reply)} transmitted bits")


@cocotb.test()
async def button(dut):
    b = Capture(dut)
    await b.reset(2)
    image = program("hid", "stdlib/usb_button.pe")
    button = 0

    async def host(pid, data=b""):
        for level in usb(pid, data):
            dut.uio_in.value = level | button
            await b.cycles(40)
            assert not b.oe

    async def expect(pid, data=b""):
        await expect_wave(b, usb(pid, data), 40, 7, 4, timeout=205)
        await b.cycles(53)

    for case in ("ack", "lost"):
        await b.load(0, image)
        await b.command(1, 1)
        await b.cycles(235)
        await host(SETUP, token(0))
        await b.cycles(53)
        await host(DATA0, bytes.fromhex("00 09 01 00 00 00 00 00"))
        await expect(ACK)
        await host(IN, token(0))
        await expect(DATA1)
        await host(ACK)
        await b.cycles(53)
        b.begin({"Button": 3, "D+": 0, "D−": 1, "Drive": 8})
        lost = case == "lost"
        reports = [1, int(lost), 0]
        for i, value in enumerate(reports):
            button = 8 if i == 0 else 0
            pid = (DATA0, DATA0 if lost else DATA1, DATA1 if lost else DATA0)[i]
            b.mark(f"DATA{int(pid == DATA1)} · {value:02}")
            await host(IN, token(0, 1))
            await expect(pid, bytes([value]))
            if i or not lost:
                await host(ACK)
                await b.cycles(53)
        b.save("usb-" + case, ["hid"], " ".join(f"{v:02}" for v in reports),
               "DATA0 repeated" if lost else "DATA0 → DATA1 → DATA0")
        await b.stop()
