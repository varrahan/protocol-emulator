# SPDX-License-Identifier: Apache-2.0
"""Restore setup, cross-channel margins and clock power after fast hold padding."""
from pathlib import Path

if __package__:
    from .hold_recovery import cells, verify_buffers
    from .margin_hold import private_targets
else:
    from hold_recovery import cells, verify_buffers
    from margin_hold import private_targets


# Each delay drives only its SRAM gate. Leave the upstream buffer,
# watchdog tap and gate enable logic intact.
BYPASS = {
    0: (2, "lane1.sram_hi_gate"),
    5: (7, "lane1.sram_lo_gate"),
}

# Old/new drive strength, x, y and row orientation. Positions are in nm.
DRIVERS = {
    "wire7155": (2, 4, 558240, 158760, "FS"),     # SRAM to context gate
    "fanout1553": (1, 2, 641280, 551880, "FS"),   # output enables
    "fanout936": (2, 4, 921600, 328860, "N"),     # RX0 to TX1
    "fanout704": (1, 2, 457440, 404460, "N"),     # RX1 to TX0
    "fanout706": (1, 2, 410880, 408240, "FS"),
    "fanout705": (1, 2, 408960, 400680, "FS"),
    "fanout681": (1, 2, 625440, 510300, "N"),    # lane 1 execute enable
}

# Protect the next short paths and the two limiting FIFO data captures.
CAPTURES = {
    "lane0.stream.received_pid[7]": (397920, 321300, "N"),
    "lane1.txq.data[5][0]": (872160, 279720, "FS"),
    "lane0.txq.data[3][4]": (471840, 468720, "FS"),
    "lane1.stream.half_period[2]": (642720, 532980, "N"),
    "lane1.packet_status[2]": (631680, 491400, "FS"),
}


def balance_targets(netlist):
    for name, (old, *_) in DRIVERS.items():
        if name not in netlist or netlist[name][0] != f"buf_{old}":
            raise ValueError(f"Unexpected setup driver {name}")
    regs = [(pins["Q"], name) for name, (master, pins) in netlist.items()
            if master == "dfrbpq_1" and pins["Q"] in CAPTURES]
    by_q = dict(regs)
    if len(regs) != len(CAPTURES) or by_q.keys() != CAPTURES.keys():
        raise ValueError("Missing or duplicate balance destination")
    return private_targets(netlist, [(by_q[q], "D") for q in CAPTURES])


def bypass_sram_delays(netlist):
    for index, (parent, gate) in BYPASS.items():
        name = f"delaybuf_{index}_clk"
        src, dst = (f"delaynet_{i}_clk" for i in (parent, index))
        pins = {(n, k) for n, (_, p) in netlist.items() for k, v in p.items() if v == dst}
        if (netlist.get(name) != ("buf_2", {"A": src, "X": dst})
                or pins != {(name, "X"), (gate, "CLK")} or netlist[gate][0] != "lgcp_1"):
            raise ValueError(f"Unexpected SRAM clock branch at {name}")
        del netlist[name]
        netlist[gate][1]["CLK"] = src


def write_balance(netlist, directory):
    directory = Path(directory)
    before = cells(Path(netlist).read_text())
    targets = balance_targets(before)
    bypass_sram_delays(before)
    with (directory / "cuts.txt").open("w") as out:
        print(*BYPASS, file=out)
    with (directory / "drivers.txt").open("w") as out:
        for name, (old, new, *site) in DRIVERS.items():
            print(name, f"buf_{old}", f"buf_{new}", *site, file=out)
    with (directory / "captures.txt").open("w") as out:
        for target, site in zip(targets, CAPTURES.values()):
            print(*target, *site, file=out)
    (directory / "locked.txt").write_text("")


def verify_balance(original, final):
    expected = cells(original)
    targets = balance_targets(expected)
    bypass_sram_delays(expected)
    for name, (_, drive, *_) in DRIVERS.items():
        expected[name] = (f"buf_{drive}", expected[name][1])
    verify_buffers(expected, cells(final), targets, "balancebuf_eco_")
    print(f"Verified {len(BYPASS)} SRAM clock bypasses, {len(DRIVERS)} resized drivers "
          f"and {len(targets)} private balance buffers")
