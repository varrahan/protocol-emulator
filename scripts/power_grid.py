# SPDX-License-Identifier: Apache-2.0
"""Require positive OpenROAD PSM connectivity evidence for both tile supplies."""
from pathlib import Path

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
