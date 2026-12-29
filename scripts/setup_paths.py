# SPDX-License-Identifier: Apache-2.0
"""Independently replay signoff timing and account for every edge and endpoint."""
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from .check_clocks import at_corner
    from .clock_trim import read_tree
else:
    from check_clocks import at_corner
    from clock_trim import read_tree


# Digest of the commands in the original Revision 6 resolved signoff SDC.
# This includes the 16.666 ns clock, loads, drivers, delays and derates.
# Ignore only blank lines and comments such as the generation timestamp.
SDC_SHA256 = "747e984aa956cb45d17a371e4115949eda4a20084ba83c0d9a65b6a027f023a1"
EDGES = ("rise rise", "rise fall", "fall rise", "fall fall")
# Nanoseconds, as reported to six decimals. Same-edge paths retain the
# pre-SNI (b98fc7d) setup floors. Opposite edges use initial Revision 6.
SETUP_FLOORS = {
    "nom_slow_1p08V_125C": (1.977273, 0.592040),
    "nom_typ_1p20V_25C": (6.808206, 2.246301),
    "nom_fast_1p32V_m40C": (8.937719, 3.050837),
}
OUTPUTS = {f"{bus}[{i}]" for i in range(8) for bus in ("uio_out", "uio_oe", "uo_out")}
SNI_PORTS = {f"uio_{bus}[{i}]" for i in (1, 2, 5, 6) for bus in ("out", "oe")}


def check_sdc(text):
    body = "".join(line + "\n" for line in text.splitlines()
                   if line.strip() and not line.lstrip().startswith("#"))
    if hashlib.sha256(body.encode()).hexdigest() != SDC_SHA256:
        raise ValueError("Signoff SDC differs from Revision 6. Review the constraints.")


def endpoints(tree):
    rising, falling, names = set(OUTPUTS), set(), set()
    for name, (kind, _, q) in tree.items():
        if kind.startswith("dfrbpq_"):
            if q and q.endswith((".stream.sni_data", ".stream.sni_enable")):
                falling.add(name + "/D")
                names.add(q)
            else:
                rising.add(name + "/D")
        elif kind == "lgcp_1":
            rising.add(name + "/GATE")
        elif kind.startswith("1P_"):
            rising.update(name + "/" + pin for pin in ("A_REN", "A_WEN"))
            for bus, width in (("A_ADDR", 8), ("A_DIN", 32), ("A_BM", 32)):
                rising.update(f"{name}/{bus}[{i}]" for i in range(width))
    if names != {f"lane{lane}.stream.sni_{field}"
                 for lane in (0, 1) for field in ("data", "enable")}:
        raise ValueError("Missing SNI data or enable register")
    if len(rising) != 2306 or len(falling) != 4:
        raise ValueError("Unexpected Revision 6 setup endpoint count")
    return rising, falling


def require_pins(group, observed, expected):
    if observed != expected:
        raise ValueError(f"{group} setup coverage differs at {sorted(observed ^ expected)[:6]}")


def parse(text, rising, falling, expected_setup, expected_hold):
    if re.search(r"^(Warning|Error):|VIOLATED", text, re.M) or not text.rstrip().endswith("END SETUP"):
        raise ValueError("STA failed, was truncated or reported a violation")
    reported = re.findall(r"^worst slack (min|max) ([-.\d]+)$", text, re.M)
    if len(reported) != 2 or {k for k, _ in reported} != {"min", "max"}:
        raise ValueError("Missing global slack")
    for kind, value in reported:
        measured = float(value)
        expected = expected_setup if kind == "max" else expected_hold
        if not math.isclose(measured, expected, abs_tol=1e-6) or measured < 0:
            raise ValueError(f"Global {kind} slack differs from routed metrics")
    groups = {}
    for line in text.splitlines():
        if line.startswith("SETUP "):
            name = line[6:]
            if name not in EDGES or name in groups:
                raise ValueError(f"Unexpected edge pair {name}")
            groups[name] = {}
        elif "(MET)" in line:
            pin, _, _, _, slack, _ = line.split()
            value = float(slack)
            if not groups or pin in groups[name] or not math.isfinite(value) or value < 0:
                raise ValueError(f"Invalid or duplicate setup slack at {pin}")
            groups[name][pin] = value
    if tuple(groups) != EDGES:
        raise ValueError("Incomplete edge pairs")
    require_pins("rise rise", set(groups["rise rise"]), rising)
    for edge in ("rise fall", "fall fall"):
        require_pins(edge, set(groups[edge]), falling)
    returns = set(groups["fall rise"])
    require_pins("fall rise outputs", returns & OUTPUTS, SNI_PORTS)
    feedback = returns - SNI_PORTS
    if len(feedback) != 2 or not feedback <= rising or not all(p.endswith("/D") for p in feedback):
        raise ValueError("Expected two rising-edge interface feedback endpoints")
    worst = min(min(g.values()) for g in groups.values())
    if not math.isclose(worst, expected_setup, abs_tol=1e-6):
        raise ValueError("Edge reports missed the global worst setup path")
    return groups


def classify(groups):
    """Keep all four clock edge pairs, separating shared I/O from register paths."""
    rr, rf, fr, ff = (groups[e] for e in EDGES)
    return {
        "rise-rise core and other ports": {p: v for p, v in rr.items() if p not in SNI_PORTS},
        "rise-rise shared ports": {p: rr[p] for p in SNI_PORTS},
        "rise-fall SNI": rf,
        "fall-rise shared ports": {p: fr[p] for p in SNI_PORTS},
        "fall-rise interface": {p: v for p, v in fr.items() if p not in SNI_PORTS},
        "fall-fall SNI": ff,
    }


def compare_setup(paths, full_cycle, half_cycle):
    """Report comparable margins, including rising launches on dual-use pads."""
    for name, endpoints in paths.items():
        edges, _ = name.split(" ", 1)
        launch, capture = edges.split("-")
        if f"{launch} {capture}" not in EDGES:
            raise ValueError(f"Unknown setup group {name}")
        limit = full_cycle if launch == capture else half_cycle
        pin = min(endpoints, key=endpoints.get)
        yield name, pin, endpoints[pin], limit


def check_setup_margins(corner, paths, worst):
    """Enforce both launch classes independently at every shared endpoint."""
    full, half = SETUP_FLOORS[corner]
    failures = []
    for name, pin, slack, floor in compare_setup(paths, full, half):
        print(f"{corner} {name} {pin} margin {slack - floor:+.6f} ns vs {floor:.6f} ns floor")
        if not math.isfinite(slack) or slack < floor:
            failures.append(f"{corner} {name} {pin} setup {slack} ns below {floor} ns")
    # Retain the independent design-wide Revision 6 check. The global
    # pre-SNI figure is diagnostic because that design had no half cycles.
    if not math.isfinite(worst) or round(worst, 6) < half:
        failures.append(f"{corner} global setup {worst} ns below initial Revision 6 {half} ns")
    print(f"{corner} worst setup slack = {worst:.6f} ns (initial R6 {half:.6f} ns)")
    print(f"{corner} historical global setup delta {worst - full:+.6f} ns (diagnostic only)")
    return failures


def replay(run, config, metrics):
    if not SETUP_FLOORS.keys() <= set(config["STA_CORNERS"]):
        raise ValueError("Missing required IHP timing corner")
    run = run.resolve()
    netlist, = run.glob("final/nl/*.nl.v")
    spef, = run.glob("final/spef/nom/*.spef")
    sta, = run.glob("*-openroad-stapostpnr")
    memory, = config["MACROS"].values()
    rising, falling = endpoints(read_tree(netlist.read_text()))
    out = run / "setup-checks"
    out.mkdir(exist_ok=True)
    result = {}
    for corner in config["STA_CORNERS"]:
        sdc = sta / corner / "resolved.sdc"
        check_sdc(sdc.read_text())
        env = dict(os.environ, NETLIST=str(netlist), PARASITICS=str(spef), CONSTRAINTS=str(sdc),
                   CELLS=at_corner(config["CELL_LIBS"], corner),
                   MEMORY=at_corner(memory["lib"], corner))
        log = out / (corner + ".rpt")
        with log.open("w") as stream:
            subprocess.run(["bash", "scripts/eda.sh", "sta", "-no_init", "-exit",
                            "scripts/setup_paths.tcl"], env=env, stdout=stream,
                           stderr=subprocess.STDOUT, check=True)
        values = [float(metrics[f"timing__{kind}__ws__corner:{corner}"]) for kind in ("setup", "hold")]
        result[corner] = classify(parse(log.read_text(), rising, falling, *values))
    with (out / "setup.csv").open("w", newline="") as stream:
        rows = csv.writer(stream, lineterminator="\n")
        rows.writerow(("corner", "group", "endpoints", "worst_pin", "setup_ns"))
        for corner, paths in sorted(result.items()):
            for name, group in paths.items():
                pin = min(group, key=group.get)
                rows.writerow((corner, name, len(group), pin, f"{group[pin]:.6f}"))
                print(f"{corner} {name} ({len(group)}) {pin} {group[pin]:.6f} ns")
    return result


if __name__ == "__main__":
    route = Path(os.environ.get("RUN", "runs/wokwi"))
    with (route / "final/metrics.csv").open() as stream:
        replay(route, json.loads((route / "resolved.json").read_text()), dict(csv.reader(stream)))
