# SPDX-License-Identifier: Apache-2.0
"""Fast-corner data repairs for the recovered 6 x 4 placement."""
from pathlib import Path
import re

if __package__:
    from .hold_recovery import cells, verify_buffers, write_clock_patches
else:
    from hold_recovery import cells, verify_buffers, write_clock_patches


# The shortest captures on the ddacf56 extraction, in slack order.
# Placement uses DEF database units. Each added buffer has one private sink.
SITES = {
    "lane0.stream.literal[14]": (76800, 234360, "FS"),
    "lane1.pc[1]": (837120, 423360, "FS"),
    # Place above the guard, east of the fixed setup clock on Metal2.
    "lane1.pc[2]": (831360, 438480, "FS"),
    "lane0.partial[10]": (233760, 143640, "FS"),
    "lane0.rx_routed": (681600, 374220, "N"),
    "lane0.rx_mail[7]": (623520, 343980, "N"),
    "lane0.partial[22]": (332160, 136080, "FS"),
    "lane0.stream.literal[15]": (144000, 211680, "FS"),
    "lane1.stream.turn[1]": (887040, 570780, "N"),
    "lane1.partial[42]": (1004640, 563220, "N"),
    "lane0.partial[40]": (556800, 154980, "N"),
    "lane0.stream.crc[11]": (276000, 487620, "N"),
    "lane0.partial[55]": (755520, 147420, "N"),
    "lane0.tx_routed": (677760, 400680, "FS"),
    "lane0.partial[58]": (797760, 139860, "N"),
    "lane0.partial[59]": (783840, 143640, "FS"),
    # Offset the change in FIFO capture skew after sizing fanout936.
    "lane1.txq.data[5][0]": (863520, 283500, "N"),
}

# Split before the existing guard so its output still feeds the capture.
GUARDED = {"lane1.pc[2]", "lane0.rx_routed", "lane0.tx_routed"}
# Allow the synchronizer leaf to shorten. Freeze the rest to protect
# launch and capture skew, including the lane 1 setup clock.
REROUTE = {"clknet_2_0_0_clk_regs"}
# Recover setup into lane1.exec_gate and the RX0 -> TX1 data path.
DRIVERS = {"fanout678": ("buf_1", "buf_2"), "fanout936": ("buf_1", "buf_2")}


def clock_nets(path):
    text = Path(path).read_text().split("\nNETS ")[1].split("\nEND NETS")[0]
    return {n: body for n, body in re.findall(r"^    - (\S+) ([^;]+);", text, re.M)
            if "+ USE CLOCK" in body}


def freeze_clocks(layout, directory):
    clocks = clock_nets(layout)
    if not REROUTE <= clocks.keys() or any("+ FIXED " in clocks[n] for n in REROUTE):
        raise ValueError("Missing or previously fixed clock route")
    write_clock_patches({n: v for n, v in clocks.items() if n not in REROUTE and "+ FIXED " not in v},
                        directory)


def fast_targets(before):
    """Resolve physical sinks from named registers and check upstream guards."""
    for name, (old, _) in DRIVERS.items():
        if name not in before or before[name][0] != old:
            raise ValueError(f"Unexpected setup driver {name}")
    registers = {}
    delays = {}
    for name, (master, pins) in before.items():
        if master == "dfrbpq_1" and pins["Q"] in SITES:
            if pins["Q"] in registers:
                raise ValueError(f"Duplicate capture {pins['Q']}")
            registers[pins["Q"]] = name
        if name.startswith("hold_guard_") and master == "dlygate4sd1_1":
            delays[pins["X"]] = name
    if registers.keys() != SITES.keys():
        raise ValueError("Missing fast hold destination")

    targets = []
    for q in SITES:
        reg = registers[q]
        data = before[reg][1]["D"]
        if q in GUARDED:
            if data not in delays:
                raise ValueError(f"Expected a private hold guard on {q}")
            targets.append((delays[data], "A"))
        elif q == "lane0.partial[22]":
            # Put this delay upstream of the mux to avoid extra coupling
            # between its output and lane0.clk_lo on the SRAM setup path.
            delay, = [pins["X"] for master, pins in before.values()
                      if master == "dlygate4sd3_1" and pins["A"] == "lane0.partial[18]"]
            inv, = [n for n, (m, p) in before.items() if m == "inv_1" and p["A"] == delay]
            targets.append((inv, "A"))
        else:
            targets.append((reg, "D"))
    if len(set(targets)) != len(SITES):
        raise ValueError("Duplicate fast hold sink")
    return targets


def write_fast(netlist, directory):
    targets = fast_targets(cells(Path(netlist).read_text()))
    with (Path(directory) / "drivers.txt").open("w") as out:
        for name, (old, new) in DRIVERS.items():
            print(name, old, new, file=out)
    with (Path(directory) / "captures.txt").open("w") as out:
        for (name, port), site in zip(targets, SITES.values()):
            print(name, port, *site, file=out)


def verify_fast(original, final):
    expected = cells(original)
    targets = fast_targets(expected)
    for name, (_, new) in DRIVERS.items():
        expected[name] = (new, expected[name][1])
    verify_buffers(expected, cells(final), targets, "fastbuf_eco_")
    print(f"Verified {len(targets)} private fast hold buffers and {len(DRIVERS)} setup driver changes")
