#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare the IHP SRAM banks and nearby logic in this project's OpenROAD DEFs.

Run from the project root with a placed or routed DEF. The route lengths are
centreline sums of the DEF segments, not the router's total with extensions.
"""
import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean


ROOT = Path(__file__).resolve().parents[1]
STD_LEF = ROOT / "pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lef/sg13cmos5l_stdcell.lef"
BUS = re.compile(r"A_(DIN|DOUT|BM|ADDR)\[\d+\]$")
OUTPUTS = {"X", "Y", "Z", "Q", "Q_N", "GCLK", "L_HI", "L_LO"}
TRANSPARENT = ("buf_", "inv_", "dlygate")
SEGMENT = re.compile(
    r"(?:ROUTED|NEW) Metal([1-4]) \( (\d+) (\d+)(?: -?\d+)? \) "
    r"\( (\*|\d+) (\*|\d+)(?: -?\d+)? \)"
)


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def layout(path):
    text = path.read_text().replace("\\", "")
    # Accept both the split memory and archived full-width layouts.
    master, = set(re.findall(r"^    - lane[01]\.sram(?:_lo|_hi)? (RM_\S+)", text, re.M))
    sram = ROOT / "src" / (master + ".lef")
    expected = 4 if "256x32" in master else 2
    lef = sram.read_text()
    sizes = {
        key: (float(w), float(h)) for key, w, h in re.findall(
            r"^MACRO (\S+).*?\bSIZE ([.0-9]+) BY ([.0-9]+)", STD_LEF.read_text() + "\n" + lef, re.M | re.S
        )
    }
    ports = {}
    for pin, body in re.findall(r"^  PIN (\S+)\n(.*?)^  END \1$", lef, re.M | re.S):
        if BUS.fullmatch(pin):
            rect, = re.findall(r"RECT\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", body)
            x, y, u, v = map(float, rect)
            ports[pin] = ((x + u) / 2, (y + v) / 2)
    if "UNITS DISTANCE MICRONS 1000 ;" not in text:
        raise ValueError("Expected the IHP 1000 DBU per micron DEF")
    cells = text.split("\nCOMPONENTS ")[1].split("\nEND COMPONENTS")[0]
    coords, kinds, pins = {}, {}, {}
    for name, cell, a, b, orient in re.findall(
        r"^    - (\S+) (\S+).*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \) (\w+)", cells, re.M
    ):
        w, h = sizes[cell]
        x, y = int(a) / 1000, int(b) / 1000
        coords[name] = (x + w / 2, y + h / 2)
        kinds[name] = cell.removeprefix("sg13cmos5l_")
        if name.endswith((".sram", ".sram_lo", ".sram_hi")):
            if orient not in {"FS", "N"}:
                raise ValueError(f"Unsupported SRAM orientation {orient}")
            pins.update({(name, k): (x + px, y + (h - py if orient == "FS" else py))
                         for k, (px, py) in ports.items()})
    if len(coords) != int(cells.split(" ;")[0]) or len(pins) != expected * len(ports) or not pins:
        raise ValueError("Missing placed SRAM banks or bus pins")
    nets, routes, vias = {}, defaultdict(Counter), {}
    blocks = text.split("\nNETS ")[1].split("\nEND NETS")[0].split("\n    - ")
    for block in blocks[1:]:
        name = block.split(" ", 1)[0]
        nets[name] = re.findall(r"\( (\S+) (\S+) \)", block.split("+ USE", 1)[0])
        for layer, x, y, a, b in SEGMENT.findall(block):
            if a != "*":
                routes[name][layer] += abs(int(a) - int(x))
            if b != "*":
                routes[name][layer] += abs(int(b) - int(y))
        vias[name] = len(re.findall(r"\) Via\d", block))
    if len(nets) != int(blocks[0].split(" ;")[0]):
        raise ValueError("Incomplete DEF nets")
    return coords, kinds, pins, nets, routes, vias


def inspect(path, bus_list=None):
    coords, kinds, pins, nets, routes, vias = layout(path)
    direct, links, sources = {}, defaultdict(dict), []
    for name, terms in nets.items():
        for inst, pin in terms:
            if (inst, pin) in pins:
                direct[inst, pin] = name
            cell = kinds.get(inst, "")
            if cell.startswith(TRANSPARENT):
                links[inst][pin in OUTPUTS] = name
            if pin in OUTPUTS and cell and not cell.startswith((*TRANSPARENT, "tie", "lgcp")):
                sources.append((inst, name))
    if direct.keys() != pins.keys():
        raise ValueError("Missing SRAM bus connections")

    def measure(keys):
        wire = Counter()
        for key in keys:
            wire.update(routes[key])
        return {
            "nets": len(keys), "um": round(sum(wire.values()) / 1000, 2),
            **{f"m{i}_um": round(wire[str(i)] / 1000, 2) for i in range(2, 5)},
            "vias": sum(vias[k] for k in keys),
        }

    def trace(net, forward):
        # Cross only single-input repeaters, inverters and hold cells. A sink
        # pin counts once even when multiple branches reach the same instance.
        stack = [(net, ())]
        seen, leaves = set(), {}
        while stack:
            key, chain = stack.pop()
            if key in seen:
                continue
            seen.add(key)
            for inst, p in nets[key]:
                if inst == "PIN" or inst.endswith((".sram", ".sram_lo", ".sram_hi")) or kinds[inst].startswith("antenna"):
                    continue
                if (p in OUTPUTS) == forward:
                    continue
                if inst in links and forward in links[inst]:
                    stack.append((links[inst][forward], chain + (key,)))
                else:
                    leaves[inst, p] = chain + (key,)
        return seen, leaves

    results = {}
    bus_nets = set()
    for bus in ("DIN", "DOUT", "BM", "ADDR"):
        trees, distances, fanout, loads = set(), [], Counter(), []
        for pin, name in direct.items():
            if BUS.fullmatch(pin[1])[1] != bus:
                continue
            if bus == "DOUT":
                fanout[len(nets[name]) - 1] += 1
            branches, ends = trace(name, bus == "DOUT")
            loads.append(len(ends))
            trees.update(branches)
            distances.extend(distance(pins[pin], coords[i]) for i, _ in ends)
        bus_nets.update(trees)
        results[bus] = {
            "pins": len(loads), "mean_endpoint_um": round(mean(distances), 2),
            "mean_endpoints": round(mean(loads), 2), "max_endpoints": max(loads),
            **measure(trees),
        }
        if fanout:
            results[bus]["first_hop_loads_histogram"] = dict(fanout)
    results["direct"] = measure(set(direct.values()))
    results["bus"] = measure(bus_nets)
    if bus_list is not None:
        bus_list.write_text("\n".join(sorted(bus_nets)) + "\n")
    nearby, reg_inputs = set(), set()
    for key, terms in nets.items():
        if len(terms) != 2 or key in bus_nets:
            continue
        a, b = (i for i, p in terms)
        if any(i not in kinds or kinds[i].startswith("antenna") or i.endswith((".sram", ".sram_lo", ".sram_hi")) for i in (a, b)):
            continue
        if distance(coords[a], coords[b]) <= 50:
            nearby.add(key)
    # Measure functional locality independently of where intermediate
    # repeaters were inserted. Count each directed driver-to-load edge.
    logic = []
    for inst, key in sources:
        for (sink, p), chain in trace(key, True)[1].items():
            if p in {"CLK", "RESET_B", "SET_B"}:
                continue
            logic.append(distance(coords[inst], coords[sink]))
            if p == "D" and kinds[sink].startswith("df"):
                reg_inputs.update(chain)
    results["logic"] = {
        "edges": len(logic), "mean_um": round(mean(logic), 2),
        "p90_um": round(sorted(logic)[round(.9 * (len(logic) - 1))], 2),
    }
    results["register_data"] = measure(reg_inputs)
    results["short_cell_pairs"] = measure(nearby)
    results["all"] = measure(set(nets))
    for i, axis in enumerate("xy"):
        axis_coords = sorted(coords[inst][i] for inst, kind in kinds.items() if kind.startswith("df"))
        stop = len(axis_coords) - 1
        results[f"reg_span90_{axis}_um"] = round(axis_coords[round(.95 * stop)] - axis_coords[round(.05 * stop)], 2)
    results["repair"] = dict(Counter(
        re.match("[a-z]+", inst)[0] for inst in kinds
        if inst.startswith(("hold", "wire", "max_", "fanout", "input", "maskbuf", "readbuf"))
    ))
    # The flow-wide metrics CSV can retain an old buffer count after
    # remove_buffers. Count the cells present in this checkpoint.
    results["cells"] = {
        "pre_fill": sum(not t.startswith(("decap", "fill")) for t in kinds.values()),
        "synthesis_buffers": sum(k.startswith("_") and t.startswith("buf_") for k, t in kinds.items()),
        "signal_inverters": sum(k.startswith("_") and t.startswith("inv_") for k, t in kinds.items()),
        "clock_buffers": sum(k.startswith(("clkbuf", "delaybuf", "clkload")) and t.startswith("buf_")
                             for k, t in kinds.items()),
        "all_buffers_and_delays": sum(t.startswith(("buf_", "dlygate")) for t in kinds.values()),
    }
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--bus-list", type=Path, help="Write traced DEF net names without escape characters")
    args = parser.parse_args()
    print(json.dumps(inspect(args.checkpoint, args.bus_list), indent=2))

