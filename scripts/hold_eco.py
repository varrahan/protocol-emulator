# SPDX-License-Identifier: Apache-2.0
"""Check that the post-route ECO removed exactly the intended data delays."""
from pathlib import Path
import csv
import math
import re

GUARD_NS = 0.110
# Keep additional margin for estimating a post-trim layout on pre-trim RC.
PREVIEW_NS = GUARD_NS + 0.020


def primary_net(path):
    text = Path(path).read_text().split("\nNETS ")[1]
    return re.search(r"^    - clk (.*?);", text, re.M | re.S)[1]


def write_patches(layout, out):
    # The Tcl decoder cannot return the four int& arguments of getRect.
    # OpenDB emits DEF patch offsets in the same order as the dbWire.
    offsets = re.findall(r"\bRECT \( ([-\d ]+) \)", primary_net(layout))
    out.write_text("\n".join(offsets))


def clock_route(path, fixed=True):
    # OpenDB may emit the paths in a different order. Keep duplicates,
    # layers, coordinates, via names, taper flags, NDR and load identities.
    net = primary_net(path)
    header, kind, route = re.split(r"\+ (ROUTED|FIXED) ", net, maxsplit=1)
    if fixed and kind != "FIXED":
        raise ValueError(f"Primary clock is not fixed in {path}")
    pins, rules = header.split("+ USE CLOCK")
    return (sorted(re.findall(r"\( .*? \)", pins)), rules.strip(),
            sorted(" ".join(p.split()) for p in re.split(r"\s+NEW ", route)))


def selected(run):
    step, = run.glob("*-project-prunehold")
    names = (step / "selected.txt").read_text().split()
    if not names or len(set(names)) != len(names) or not all(re.fullmatch(r"hold\d+", n) for n in names):
        raise ValueError("Invalid hold selection")
    return set(names)


def check_selection(step, removed):
    """Check the screen independently of the physical cell names in the DEF."""
    touched = set()
    owners = set()
    with (step / "destinations.csv").open() as f:
        for row in csv.DictReader(f):
            pin = row["destination"]
            if not pin or pin in touched:
                raise ValueError(f"Invalid or repeated hold destination {pin}")
            touched.add(pin)
            owners.add(row["cell"])
    screened = set()
    with (step / "selection.csv").open() as f:
        for row in csv.DictReader(f):
            if row["remove"] == "1":
                scores = [float(row[key]) for key in ("single_ns", "joint_ns", "confirmed_ns")]
                if not all(math.isfinite(s) and s >= GUARD_NS for s in scores):
                    raise ValueError(f"Hold guard failed for {row['cell']}")
                projected = float(row["projected_ns"])
                if not math.isfinite(projected) or projected < PREVIEW_NS:
                    raise ValueError(f"Trimmed-clock screen failed for {row['cell']}")
                screened.add(row["cell"])
    if owners != removed or screened != removed:
        raise ValueError("Hold selection and destination reports disagree")
    print(f"Verified {len(touched)} distinct destinations at the {GUARD_NS*1000:g} ps screen.")


def check_eco(run):
    first, = run.glob("*-openroad-detailedrouting/*.def")
    final, = run.glob("final/def/*.def")
    ref = clock_route(first, fixed=False)
    if ref != clock_route(final):
        raise ValueError("Primary clock routing changed during the ECO")
    nl, = run.glob("*-openroad-detailedrouting/*.nl.v")
    result, = run.glob("final/nl/*.nl.v")
    pattern = re.compile(r"\bsg13cmos5l_dlygate4sd3_1\s+(hold\w+)\s+\(")
    before = set(pattern.findall(nl.read_text()))
    after = set(pattern.findall(result.read_text()))
    step, = run.glob("*-project-prunehold")
    added = (step / "added.txt").read_text().split() if (step / "added.txt").exists() else []
    if (not after or before - after != selected(run) or after - before != set(added)
            or not all(re.fullmatch(r"hold_guard_\d+", n) for n in added)):
        raise ValueError("Final hold repairs differ from the selected ECO")
    check_selection(step, before - after)
    print(f"Primary clock preserved across {len(ref[2])} route records. "
          f"Pruned {len(before-after)} of {len(before)} holds, added {len(added)}, {len(after)} remain.")
