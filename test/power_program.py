# SPDX-License-Identifier: Apache-2.0
"""Generate the exact program memory used by the gate power bench."""
from pathlib import Path
import sys

from examples.programs import EXAMPLES
from tools.assembler import Program, pattern


RECEIVE = ("usb_rx", "ether_rx")


def payload_for(usb):
    return (bytes.fromhex("ff ff 00 7e 55 f8 1f ff") if usb else
            bytes.fromhex("ff ff ff ff ff ff 02 00 00 00 00 01 88 b5")+bytes(range(46)))


def receive_wave(name):
    """Send one reference packet to both lanes, with the same window as TX."""
    from packet_checks import ethernet, manchester, usb

    low_speed = name == "usb_rx"
    body = payload_for(low_speed)
    samples = usb(0xc3, body) if low_speed else manchester(ethernet(body))
    line = [v * 0x11 for v in samples for _ in range(40 if low_speed else 3)]
    idle = 0x22 if low_speed else 0
    cycles = 4352 if low_speed else 4272
    assert len(line) == (4240 if low_speed else 3456)
    return [idle] * 16 + line + [idle] * (cycles - 16 - len(line))


def program(name):
    p = Program()
    if name in RECEIVE:
        usb = name == "usb_rx"
        p.link("usb" if usb else "ethernet")
        p.receive_packet(512, 10 if usb else 64)
        p.emit("tx", hit=0)
    elif name in ("usb_data", "ether_frame"):
        usb = name == "usb_data"
        payload = payload_for(usb)
        p.link("usb" if usb else "ethernet")
        for i in range(0, len(payload), 4):
            p.store_packet(512+i, payload[i:i+4])
        p.send_packet(512, len(payload), pid=0xc3 if usb else 0)
        p.emit("tx", hit=0)  # Park after the packet and mandatory gap.
    elif name == "delay":
        p.emit("after", 4096, pins="---1")
        p.emit("after", 4096, pins="---0", hit=0)
    elif name in ("guard", "pin", "capture", "combined"):
        if name in ("guard", "combined"):
            p.watch(timeout=8192, on_timeout="expired")
        if name == "pin":
            p.watch(abort=pattern("1---"), on_abort="expired")
        if name in ("capture", "combined"):
            p.capture(0)
            p.emit("pins", pattern("1---"), op="cmp")
        else:
            p.emit("pins", pattern("---1"), op="cmp")
        p.label("expired")
        p.emit(op="halt")
    else:
        return EXAMPLES[name]()
    return p


if __name__ == "__main__":
    words = program(sys.argv[1]).words()
    with open(sys.argv[2], "w") as f:
        for word in words:
            print(f"{word:016x}", file=f)
    if sys.argv[1] in RECEIVE:
        with Path(sys.argv[2]).with_name("wave.hex").open("w") as wave:
            for sample in receive_wave(sys.argv[1]):
                print(f"{sample:02x}", file=wave)
    print(len(words))
