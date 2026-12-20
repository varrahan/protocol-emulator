# SPDX-License-Identifier: Apache-2.0
"""Rebuild the routing view for the shared VPWR supply on this tile.

The foundry LEF reserves Metal4 between VDD! and VDDARRAY! even when
both are connected to the same supply. Retain the two full-height side
obstructions. Remove only the redundant crossbar between the pins, after
checking the original GDS. Never modify the installed PDK or its GDS.
"""
from hashlib import sha256
from pathlib import Path
import argparse
import re

import klayout.db as db

NAME = "RM_IHPSG13_1P_256x64_c2_bm_bist"
ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "pdk/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram"


def generate():
    lef = (LIB / f"lef/{NAME}.lef").read_bytes()
    if sha256(lef).hexdigest() != "246405148ef9df63af32d955f20491c4d087678d03cbfec3eb3ad6653fc8d4c3":
        raise ValueError("Unexpected IHP abstract. Check the new power geometry.")
    layout = db.Layout()
    layout.read(str(LIB / f"gds/{NAME}.gds"))
    metal = db.Region(layout.cell(NAME).begin_shapes_rec(layout.find_layer(50, 0)))
    before, layer, obs = lef.decode().partition("    LAYER Metal4 SPACING 0.21 ;")
    spans = re.findall(r"      RECT ([\d.]+) 39.085 ([\d.]+) 45.205 ;\n", obs)
    if len(spans) != 64:
        raise ValueError("Unexpected number of split power columns")
    for left, right in spans:
        # Side blockages already span the full height of the macro.
        x0 = re.search(rf"      RECT {re.escape(left)} 0 ([\d.]+) 118.78 ;", obs)[1]
        x1 = re.search(rf"      RECT ([\d.]+) 0 {re.escape(right)} 118.78 ;", obs)[1]
        gap = db.DBox(float(x0), 39.085, float(x1), 45.205).to_itype(layout.dbu)
        if not (metal & db.Region(gap)).is_empty():
            raise ValueError(f"Cannot open routing slot over Metal4 at {gap}")
        obs = obs.replace(f"      RECT {left} 39.085 {right} 45.205 ;\n", "")
    header = "# Modified for common VPWR by scripts/sram_lef.py. Keep VDD! and VDDARRAY! tied.\n"
    return header + "\n".join(line.rstrip() for line in (before + layer + obs).splitlines()) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify without writing")
    args = parser.parse_args()
    view = ROOT / "src" / (NAME + ".lef")
    expected = generate()
    if args.check:
        if view.read_text() != expected:
            raise SystemExit("SRAM routing abstract differs from the verified view")
    else:
        view.write_text(expected)
