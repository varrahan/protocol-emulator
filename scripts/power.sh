#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Use via make power from the project root with the WSL toolchain.
set -euo pipefail
run=$(realpath "${RUN:-runs/wokwi}")
out=$(realpath -m "${POWER_OUT:-test/output/power}")
mkdir -p "$out"
export PYTHONPATH="$PWD"
lib="$PDK_ROOT/$PDK/libs.ref"
std="$lib/sg13cmos5l_stdcell"
top=tt_um_varrahan_protocol_emulator
export NETLIST="$run/final/nl/$top.nl.v"
export PARASITICS="$run/final/spef/nom/$top.nom.spef"
export ACTIVITY="$out/activity.vcd"
read -r -a corners <<< "${POWER_CORNERS:-typ_1p20V_25C slow_1p08V_125C fast_1p32V_m40C}"
python test/functional_cells.py "$std/verilog/sg13cmos5l_stdcell.v" "$out/functional_cells.v"
iverilog -g2012 -DSIM -DFUNCTIONAL -s power_tb -o "$out/measure.vvp" \
    test/sram_model/*.v "$std/verilog/sg13cmos5l_udp.v" "$out/functional_cells.v" \
    "$NETLIST" test/power_tb.v
while read -r task program count cycles <&3; do
    opts=("+$task")
    if [[ "$task" == spi || "$task" == single || "$task" == spi0 ]]; then opts+=(+loopback); fi
    rows=$(python test/power_program.py "$program" "$out/image.hex")
    (cd "$out" && vvp measure.vvp "+rows=$rows" "+count=$count" "+cycles=$cycles" "${opts[@]}") > "$out/$task.sim" || { cat "$out/$task.sim"; exit 1; }
    python scripts/power_vcd.py "$ACTIVITY" "$cycles"
    if [[ ${POWER_KEEP_VCD:-0} == 1 ]]; then cp "$ACTIVITY" "$out/$task.vcd"; fi
    for corner in "${corners[@]}"; do
        # IHP pairs fast -40 C logic with the -55 C memory view.
        export CELLS="$std/lib/sg13cmos5l_stdcell_$corner.lib"
        export MEMORY="$lib/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x32_c2_bm_bist_${corner/m40C/m55C}.lib"
        sdc=("$run"/*-openroad-stapostpnr/"nom_$corner"/resolved.sdc)
        export CONSTRAINTS="${sdc[0]}"
        rpt="$out/$task-$corner.rpt"
        bash scripts/eda.sh sta -no_init -exit scripts/power.tcl > "$rpt" 2>&1 || { tail -12 "$rpt"; exit 1; }
        # Partial VCD annotation would allow vectorless estimates to hide
        # clock-gate effects. Reject incomplete or empty profiles.
        if ! grep -Eq '^unannotated[[:space:]]+0$' "$rpt" ||
           ! grep -Eq '^vcd[[:space:]]+[1-9][0-9]*$' "$rpt"; then
            echo "Incomplete VCD annotation in $rpt" >&2
            exit 1
        fi
        grep -q '^Total' "$rpt" || { tail -18 "$rpt"; exit 1; }
        printf '%s %s ' "$task" "$corner"
        grep '^Total' "$rpt"
    done
done 3< test/power_cases.txt
python scripts/power_report.py "$out" "${corners[@]}"
