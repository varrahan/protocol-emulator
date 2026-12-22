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
for setting in "stopped uart_tx 0 1024" "waiting uart_tx 0 1024" \
               "uart uart_tx 1 5212" "spi spi_mode0 8 833" "pulses pulse_tx 8 4817" \
               "delay delay 0 8192" "guard guard 0 4096" "single spi_mode0 8 833" \
               "pin pin 0 4096" "capture capture 0 4096" "combined combined 0 4096" \
               "ps2 ps2_rx 0 44000" "spi0 spi_mode0 8 833" \
               "usb_data usb_data 0 4352" "ether_frame ether_frame 0 4272" \
               "usb_rx usb_rx 0 4352" "ether_rx ether_rx 0 4272"; do
    read -r task program count cycles <<< "$setting"
    opts=("+$task")
    if [[ "$task" == spi || "$task" == single || "$task" == spi0 ]]; then opts+=(+loopback); fi
    rows=$(python test/power_program.py "$program" "$out/image.hex")
    (cd "$out" && vvp measure.vvp "+rows=$rows" "+count=$count" "+cycles=$cycles" "${opts[@]}") > "$out/$task.sim" || { cat "$out/$task.sim"; exit 1; }
    for corner in "${corners[@]}"; do
        # IHP pairs fast -40 C logic with the -55 C memory view.
        export CELLS="$std/lib/sg13cmos5l_stdcell_$corner.lib"
        export MEMORY="$lib/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x64_c2_bm_bist_${corner/m40C/m55C}.lib"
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
done
python scripts/power_report.py "$out" "${corners[@]}"
