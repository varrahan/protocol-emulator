# SPDX-License-Identifier: Apache-2.0
"""Check the routed responder with shortened core phases, retaining the original SDC."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PERIOD = 16_666_000  # fs
CORNERS = ("slow_1p08V_125C", "typ_1p20V_25C", "fast_1p32V_m40C")
TCL = """
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design $::env(TOP)
read_spef $::env(SPEF)
read_sdc $::env(SDC)
if {![check_setup -verbose]} { error "Timing constraints incomplete" }
report_clock_properties
report_worst_slack -max -digits 6
report_worst_slack -min -digits 6
foreach check {min max} {
    report_checks -path_delay $check -group_path_count 8 -sort_by_slack -digits 6 -format full_clock_expanded
}
puts "BEGIN PULSE"
report_check_types -min_period -min_pulse_width -digits 6
puts "END PULSE"
exit
"""


def waveforms(duty_pct, extra_ps):
    """One waveform per shortest possible phase, also checking the shortest period."""
    high = int(PERIOD * Decimal(str(duty_pct)) / 100)
    shrink = 2 * extra_ps * 1000
    if shrink < 0 or min(high, PERIOD - high) <= shrink:
        raise ValueError("Jitter must be nonnegative and leave both clock phases positive")
    if not shrink:
        yield "base", PERIOD, high
    else:
        yield "high", PERIOD - shrink, high - shrink
        yield "low", PERIOD - shrink, high


def check(args, pdk, lib, top, corner):
    sdc_file, = args.route.glob(f"*-openroad-stapostpnr/nom_{corner}/resolved.sdc")
    source = sdc_file.read_text()
    clock = "-period 16.6660 [get_ports {clk}]"
    if source.count(clock) != 1 or "set_clock_uncertainty 0.2500 clk" not in source:
        raise ValueError(f"Unexpected 60 MHz clock or uncertainty in {sdc_file}")
    sram = corner.replace("m40C", "m55C")
    env = dict(os.environ, TOP=top, PDK_ROOT=str(ROOT / "pdk"), PDK=pdk["PDK"],
               LIBRELANE_VERSION=pdk["FLOW_VERSION"],
               NETLIST=str(args.route / f"final/nl/{top}.nl.v"),
               SPEF=str(args.route / f"final/spef/nom/{top}.nom.spef"),
               CELLS=str(lib / f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{corner}.lib"),
               MEMORY=str(lib / f"sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_{sram}.lib"))
    passed = True
    for duty in args.duties:
        for phase, period, high in waveforms(duty, args.extra_jitter_ps):
            out = args.out / corner / f"{duty}pct-{args.extra_jitter_ps}ps-{phase}"
            out.mkdir(parents=True, exist_ok=True)
            timing = f"-period {period/1e6:.6f} -waveform {{0.000000 {high/1e6:.6f}}} [get_ports {{clk}}]"
            (out / "clock.sdc").write_text(source.replace(clock, timing))
            (out / "check.tcl").write_text(TCL)
            log = out / "sta.log"
            with log.open("w") as stream:
                subprocess.run(["bash", "scripts/eda.sh", "sta", "-no_init", "-exit", out / "check.tcl"],
                               cwd=ROOT, env=dict(env, SDC=str(out / "clock.sdc")),
                               stdout=stream, stderr=subprocess.STDOUT, check=True)
            report = log.read_text()
            if "END PULSE" not in report or re.search(r"^(Warning|Error):", report, re.M):
                raise RuntimeError(f"Check STA input and coverage in {log}")
            setup, hold = map(float, re.findall(r"^worst slack (?:max|min) ([-.\d]+)", report, re.M))
            pulse = report.split("BEGIN PULSE")[1].split("END PULSE")[0]
            ok = min(setup, hold) >= 0 and "(MET)" in pulse and "VIOLATED" not in pulse
            passed &= ok
            print(corner, f"{duty}%", phase, f"setup {setup:+.6f} ns  hold {hold:+.6f} ns",
                  "PASS" if ok else "FAIL", flush=True)
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", type=Path, default=ROOT / "runs/sni-grid")
    parser.add_argument("--out", type=Path, default=ROOT / "test/output/sni-core-sta")
    parser.add_argument("--duties", type=Decimal, nargs="+", default=[45, 50, 55])
    parser.add_argument("--extra-jitter-ps", type=int, default=0,
                        help="Peak jitter per edge additional to the SDC's 250 ps uncertainty")
    args = parser.parse_args()
    args.out, args.route = args.out.resolve(), args.route.resolve()
    pdk = json.loads((ROOT / "runs/wokwi/pdk.json").read_text())
    lib = ROOT / "pdk" / pdk["PDK"] / "libs.ref"
    top = json.loads((args.route / "resolved.json").read_text())["DESIGN_NAME"]
    with ThreadPoolExecutor(len(CORNERS)) as pool:
        results = list(pool.map(lambda c: check(args, pdk, lib, top, c), CORNERS))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
