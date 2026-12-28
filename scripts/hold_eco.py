# SPDX-License-Identifier: Apache-2.0
"""Check that the post-route ECO removed exactly the intended data delays."""
from pathlib import Path
import csv
import math
import re

GUARD_NS = 0.110
# Re-extraction after the SNI clock changes reduced one projected margin
# by 46.6 ps. Reserve 50 ps while screening on the pre-trim parasitics.
PREVIEW_NS = GUARD_NS + 0.050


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


def check_margin(run, final):
    """Match both sides of each added delay to the original driver and sink."""
    step, = run.glob("*-project-padhold")
    original, = run.glob("*-project-routeclocks/*.def")
    names = (step / "added.txt").read_text().split()
    targets = (step / "targets.txt").read_text().split()
    if (len(names) != len(targets) or len(set(names)) != len(names)
            or len(set(targets)) != len(targets)
            or not all(re.fullmatch(r"hold_margin_\d+", n) for n in names)):
        raise ValueError("Invalid post-trim hold selection")

    def signals(path):
        nets = path.read_text().split("\nNETS ")[1].split("\nEND NETS")[0]
        for header in re.findall(r"^    - \S+ (.*?)\+ USE SIGNAL", nets, re.M):
            yield {f"{cell}/{pin}" for cell, pin in re.findall(r"\( (\S+) (\S+) \)", header)}

    wanted = set(targets)
    drivers = {}
    for pins in signals(original):
        for target in pins & wanted:
            if len(pins) != 2 or target in drivers:
                raise ValueError(f"Shared or duplicate hold target {target}")
            drivers[target], = pins - {target}
    if drivers.keys() != wanted:
        raise ValueError("Missing original post-trim hold target")
    links = {}
    for pins in signals(final):
        for pin in pins:
            if pin.startswith("hold_margin_"):
                if len(pins) != 2 or pin in links:
                    raise ValueError(f"Invalid post-trim connection at {pin}")
                links[pin], = pins - {pin}
    if set(links) != {f"{n}/{p}" for n in names for p in ("A", "X")} or {
        links[n + "/X"]: links[n + "/A"] for n in names
    } != drivers:
        raise ValueError("Post-trim hold repair changed a data path")
    return set(names)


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
    delayed = check_margin(run, final)
    if (not after or before - after != selected(run) or after - before != set(added) | delayed
            or not all(re.fullmatch(r"hold_guard_\d+", n) for n in added)):
        raise ValueError("Final hold repairs differ from the selected ECO")
    check_selection(step, before - after)
    print(f"Primary clock preserved across {len(ref[2])} route records. "
          f"Pruned {len(before-after)} of {len(before)} holds, added {len(added)} before trim "
          f"and {len(delayed)} after trim, {len(after)} remain.")
