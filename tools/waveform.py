# SPDX-License-Identifier: Apache-2.0
"""Self-contained trace exports. No external viewer libraries required."""
import json
from dataclasses import fields
from pathlib import Path


def write_html(path, image, trace, frames):
    data = dict(name=image.name, hz=image.hz, labels=image.labels, listing=image.listing,
                registers=image.registers, pins=image.pins, frames=frames,
                signals={f.name: [getattr(t, f.name) for t in trace] for f in fields(trace[0])})
    template = Path(__file__).with_name("waveform.html").read_text(encoding="utf-8")
    payload = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    path.write_text(template.replace("/*TRACE_DATA*/", payload), encoding="utf-8")


def write_vcd(path, trace, hz):
    """Timestamp edges from absolute clock numbers to avoid accumulated drift."""
    widths = dict(raw=4, pins=4, row=8, pc=8, drive=4, oe=4, rx=8, tx=8, count=8,
                  age=16, equal=1, mark=1, remaining=16, cause=2, busy=1, tx_used=4,
                  rx_used=4, width=16, captured=1, done=1, retired=1)
    extra = dict(fault=1, **{f"R{i}": 8 for i in range(4)}, **{f"P{i}": 1 for i in range(4)})
    signals = widths | extra
    previous = {}
    with path.open("w", encoding="ascii") as out:
        out.write("$timescale 1ps $end\n$scope module channel $end\n$var wire 1 ! clk $end\n")
        for name, width in signals.items():
            out.write(f"$var wire {width} {name} {name} $end\n")
        out.write("$upscope $end\n$enddefinitions $end\n#0\n0!\n")
        for t in trace:
            rise = ((2 * t.cycle - 1) * 500_000_000_000 + hz // 2) // hz
            fall = (t.cycle * 1_000_000_000_000 + hz // 2) // hz
            out.write(f"#{rise}\n1!\n")
            values = {name: getattr(t, name) for name in widths}
            values["fault"] = bool(t.fault)
            for i, reg in enumerate(t.regs):
                values[f"R{i}"] = reg
                values[f"P{i}"] = t.drive >> i & 1 if t.oe >> i & 1 else "z"
            for name, value in values.items():
                if previous.get(name) != value:
                    if signals[name] == 1:
                        bit = "z" if value == "z" else int(value)
                        out.write(f"{bit}{name}\n")
                    else:
                        out.write(f"b{value:b} {name}\n")
            previous = values
            out.write(f"#{fall}\n0!\n")
