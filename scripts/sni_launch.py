# SPDX-License-Identifier: Apache-2.0
"""Verify the factored SNI cones against the original signals on the same die."""
from itertools import product
import re


# The old branch is still in use outside the launch circuit. Compare the
# original and local cones for every combination of the five cut signals.
BRANCHES = (
    ("_21858_", "C", "_05210_", "tx0_drive",
     ("_10151_", "_10165_", "_10125_", "net1064", "net859")),
    ("_21850_", "A", "_04865_", "tx1_drive",
     ("_09330_", "net1274", "net2016", "_09934_", "net1032")),
)


def parse(text):
    cells, drivers = {}, {}
    for kind, name, body in re.findall(
            r"^ sg13cmos5l_(\w+) (\S+)\s+\(([^;]+)\);", text.replace("\\", ""), re.M):
        pins = dict(re.findall(r"\.(\w+)\(\s*([^\s)]+)\s*\)", body))
        cells[name] = kind.rsplit("_", 1)[0], pins
        for output in ("X", "Y", "Q", "GCLK"):
            if output in pins:
                drivers[pins[output]] = name
    return cells, drivers


def evaluate(signal, values, cells, drivers):
    if signal in values:
        return values[signal]
    kind, ports = cells[drivers[signal]]
    inputs = {k: evaluate(n, values, cells, drivers)
              for k, n in ports.items() if k not in ("Y", "X")}
    if kind == "buf":
        return inputs["A"]
    if kind == "nor2b":
        return not inputs["A"] and inputs["B_N"]
    if kind in ("nor2", "nor3"):
        return not any(inputs.values())
    if kind in ("nand2", "nand3"):
        return not all(inputs.values())
    if kind in ("and2", "and3"):
        return all(inputs.values())
    if kind == "or2":
        return any(inputs.values())
    raise ValueError(f"Unexpected SNI launch gate {kind} driving {signal}")


def check_launch(before, after):
    original, old_drivers = parse(before)
    cells, drivers = parse(after)
    for name, pin, old, new, cut in BRANCHES:
        if original[name][1][pin] != old or cells[name][1][pin] != new:
            raise ValueError(f"Unexpected logic at {name}/{pin}")
        for bits in product((False, True), repeat=len(cut)):
            values = dict(zip(cut, bits))
            reference = evaluate(old, values, original, old_drivers)
            if (reference != evaluate(old, values, cells, drivers)
                    or reference != evaluate(new, values, cells, drivers)):
                raise ValueError(f"Inequivalent launch logic for {new} at {values}")

    def source(net, gates, outputs):
        while net in outputs and gates[outputs[net]][0] == "buf":
            net = gates[outputs[net]][1]["A"]
        return net

    for name, pin in (("_28688_", "B"), ("_25278_", "S"), ("_25290_", "B"),
                      ("_25270_", "B"), ("_25289_", "B"), ("_25217_", "A"),
                      ("_31312_", "A"), ("_23507_", "C"), ("_25276_", "A")):
        if (source(original[name][1][pin], original, old_drivers)
                != source(cells[name][1][pin], cells, drivers)):
            raise ValueError(f"Non-equivalent SNI buffer tap at {name}/{pin}")
    print("Verified 64 launch control combinations and nine equivalent data taps")
