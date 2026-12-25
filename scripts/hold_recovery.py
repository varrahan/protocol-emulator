# SPDX-License-Identifier: Apache-2.0
"""Timing repairs on the routed 6 x 4 placement. All distances are in DEF units."""
from pathlib import Path
import re

# Smaller repeaters on pin_sync[7] add delay before interface_gate/GATE.
RESIZE = {
    "wire2189": ("buf_4", "buf_1"),
    "wire2187": ("buf_4", "buf_2"),
}

# One local data repeater at each short capture. Anchor the placement
# to the register output names rather than synthesis-generated cell IDs.
SITES = {
    "lane1.txq.data[5][0]": (865440, 283500, "N"),
    "lane0.txq.data[3][4]": (473760, 468720, "FS"),
}

# Retain the shared core, packet and FIFO branches that set the limiting
# data paths' launch/capture skew on this routed placement.
LOCKED = (
    "clknet_1_1_1_core_clk", "clknet_0_lane0.packet_clk_regs", "clknet_0_lane0.packet_clk",
    "delaynet_44_clk", "delaynet_51_clk", "delaynet_18_clk", "delaynet_19_clk",
    "delaynet_16_clk", "delaynet_17_clk",
)


def protected_branches(path):
    text = Path(path).read_text().split("\nNETS ")[1].split("\nEND NETS")[0]
    result = {name: body for name, body in re.findall(r"^    - (\S+) ([^;]+);", text, re.M)
              if name in LOCKED}
    if set(result) != set(LOCKED) or any("+ USE CLOCK" not in net for net in result.values()):
        raise ValueError("Missing recovery clock routes")
    return result


def write_locks(layout, directory):
    nets = protected_branches(layout)
    with (Path(directory) / "locked.txt").open("w") as out:
        for name in LOCKED:
            offsets = re.findall(r"\bRECT \( ([-\d ]+) \)", nets[name])
            print(name, "{" + " ".join(offsets) + "}", file=out)


def cells(text):
    """Map the named connections of the unpowered OpenROAD netlist."""
    result = {}
    for master, name, body in re.findall(
            r"^[ \t]+(\w+)[ \t]+(\S+)\s+\(([^;]*)\);",
            text.replace("\\", ""), re.M):
        # Final fill adds only physical cells with no signal pins.
        if not body.strip() and re.fullmatch(r"sg13cmos5l_(?:fill|decap)_\d+", master):
            continue
        if name in result:
            raise ValueError(f"Duplicate instance {name}")
        result[name] = (master.removeprefix("sg13cmos5l_"),
                        dict(re.findall(r"\.(\w+)\(\s*([^\s)]*)\s*\)", body)))
    return result


def targets(before):
    for name, (old, _) in RESIZE.items():
        if name not in before or before[name][0] != old:
            raise ValueError(f"Unexpected data driver {name}")
    by_q = {}
    for name, (cell, pins) in before.items():
        if cell == "dfrbpq_1" and pins.get("Q") in SITES:
            if pins["Q"] in by_q:
                raise ValueError(f"Duplicate register {pins['Q']}")
            by_q[pins["Q"]] = name
    if by_q.keys() != SITES.keys():
        raise ValueError("Missing hold repair destination")
    return by_q


def write_recovery(netlist, directory):
    by_q = targets(cells(Path(netlist).read_text()))
    with (Path(directory) / "drivers.txt").open("w") as out:
        for name, (old, new) in RESIZE.items():
            print(name, old, new, file=out)
    with (Path(directory) / "captures.txt").open("w") as out:
        for q, site in SITES.items():
            print(by_q[q], *site, file=out)


def verify_recovery(original, final):
    """Reconstruct the only allowed changes to the pre-repair netlist."""
    expected = cells(original)
    actual = cells(final)
    by_q = targets(expected)
    for name, (_, new) in RESIZE.items():
        expected[name] = (new, expected[name][1])

    added = actual.keys() - expected.keys()
    buffers = {}
    used = {net for _, pins in expected.values() for net in pins.values()}
    for name in added:
        cell, pins = actual[name]
        if (not re.fullmatch(r"fifobuf_eco_\d+", name) or cell != "buf_1"
                or pins.keys() != {"A", "X"} or not pins["X"]
                or pins["X"] in used or pins["X"] in buffers):
            raise ValueError(f"Unexpected hold buffer {name}")
        buffers[pins["X"]] = name
    for reg in by_q.values():
        if reg not in actual or "D" not in actual[reg][1]:
            raise ValueError(f"Missing capture {reg}")
        dest = actual[reg][1]["D"]
        if dest not in buffers:
            raise ValueError(f"Missing local buffer at {reg}/D")
        name = buffers.pop(dest)
        data = expected[reg][1]
        expected[name] = ("buf_1", {"A": data["D"], "X": dest})
        data["D"] = dest
    if actual != expected:
        bad = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
        raise ValueError(f"Unexpected changes after hold recovery at {bad[:5]}")
    print(f"Verified {len(RESIZE)} driver changes and {len(added)} local data buffers")
