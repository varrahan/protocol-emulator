# SPDX-License-Identifier: Apache-2.0
"""Require positive OpenROAD PSM connectivity evidence for both tile supplies."""
from pathlib import Path
import re

RAILS = ("VPWR", "VGND")
METRIC = "design__power_grid_violation__count"
INITIAL = "project__pre_extension_grid_errors"


def grid_metrics(log, previous=None):
    """An absent PSM error file alone does not demonstrate connectivity."""
    log = Path(log)
    text = log.read_text()
    counts = {}
    for rail in RAILS:
        report = log.parent / f"{rail}-grid-errors.rpt"
        errors = report.read_text() if report.is_file() else ""
        count = errors.count("bbox =")
        if (errors.strip() or "PSM-0025" in text or
                f"All shapes on net {rail} are connected." not in text):
            raise ValueError(f"Unverified {rail} connectivity in {log} ({count} markers)")
        counts[f"{METRIC}__net:{rail}"] = count
    counts[METRIC] = sum(counts.values())
    # GeneratePDN reports per-net counts only when it finds error files.
    # Preserve those measurements once, even when resuming after routing.
    if previous is not None:
        for key in tuple(counts):
            original = key.replace(METRIC, INITIAL)
            if original in previous:
                counts[original] = previous[original]
            elif INITIAL not in previous and key in previous:
                counts[original] = previous[key]
    return counts


def check_grid_reports(run, metrics):
    """Tie the published counters to both PSM runs and the independent IR report."""
    for step in ("checkextendedgrid", "checkroutedgrid"):
        log, = run.glob(f"*-project-{step}/project-{step}.log")
        for key, count in grid_metrics(log).items():
            if int(metrics[key]) != count:
                raise ValueError(f"{key} disagrees with {log}")
    report, = run.glob("*-openroad-irdropreport/irdrop.rpt")
    text = report.read_text()
    for rail in RAILS:
        if "PSM-0025" in text or f"All shapes on net {rail} are connected." not in text:
            raise ValueError(f"{report} did not confirm connectivity of {rail}")


def check_power_pins(text):
    """Check named rail connections on the final OpenROAD powered netlist."""
    for rail in RAILS:
        if not re.search(rf"^\s*inout\s+{rail}\s*;", text, re.M):
            raise ValueError(f"Missing supply port {rail}")
    gates, muxes, memories = set(), set(), set()
    for master, name, body in re.findall(
            r"^\s*(sg13cmos5l_lgcp_1|sg13cmos5l_mux2_\d+|RM_IHPSG13_\w+)"
            r"\s+\\?(\S+)\s+\(([^;]*)\);", text, re.M):
        supplies = {"VDD": "VPWR", "VSS": "VGND"}
        if master == "sg13cmos5l_lgcp_1":
            gates.add(name)
        elif master.startswith("RM_IHPSG13_"):
            memories.add(name)
            supplies = {"VDD!": "VPWR", "VDDARRAY!": "VPWR", "VSS!": "VGND"}
        elif name.endswith(".sni_oe_mux"):
            muxes.add(name)
        else:
            continue
        for pin, rail in supplies.items():
            nets = re.findall(rf"\.\\?{pin}\s*\(\s*([^\s)]*)\s*\)", body)
            if nets != [rail]:
                raise ValueError(f"Expected {name}/{pin} on {rail}, got {nets}")
    if len(gates) != 40 or muxes != {"lane0.sni_oe_mux", "lane1.sni_oe_mux"}:
        raise ValueError("Expected 40 clock gates and both SNI output-enable muxes")
    if memories != {f"lane{i}.sram_{bank}" for i in (0, 1) for bank in ("lo", "hi")}:
        raise ValueError("Missing SRAM power connections")
