# SPDX-License-Identifier: Apache-2.0
# A global top-N report misses noncritical repairs. Probe each delay
# cell separately and ask for the tightest path through its output.
read_liberty $::env(CELLS)
read_liberty $::env(MEMORY)
read_verilog $::env(NETLIST)
link_design tt_um_varrahan_protocol_emulator
read_spef $::env(PARASITICS)
read_sdc $::env(CONSTRAINTS)
if {[info exists ::env(HOLD_MASK)]} {
    read_sdf $::env(HOLD_MASK)
    report_worst_slack -min -digits 6
    # Reserve headroom on the half-cycle paths for duty cycle and jitter.
    if {[info exists ::env(SNI_LAUNCH)]} {
        report_checks -to [get_pins $::env(SNI_LAUNCH)] -path_delay max \
            -slack_max [expr {[info exists ::env(SNI_HEADROOM)] ? 1.40 : 0.0}] \
            -group_path_count 256 -endpoint_path_count 64 \
            -format full -digits 6 -no_line_splits
    }
    if {[info exists ::env(READ_HEADROOM)]} {
        # Data padding on local feedback also consumes setup from SRAM.
        # Include the full RX register and TX head paths in the sizing pass.
        foreach group [list [get_pins */D] [get_pins *gate/GATE]] {
            report_checks -from [get_cells {lane*.sram_lo lane*.sram_hi}] -to $group \
                -path_delay max -slack_max 3.60 -group_path_count 256 -endpoint_path_count 4 \
                -format full -digits 6 -no_line_splits
        }
    }
    # New short paths can bypass all existing repair cells. Record
    # register data pin margins for the final selection at each corner.
    if {[file tail $::env(HOLD_MASK)] in {confirm.sdf trim.sdf sized.sdf guard.sdf}} {
        foreach pin [get_pins *sram_*/A_*] {
            set name [get_full_name $pin]
            if {[regexp {/A_(DIN|BM|ADDR|REN|WEN)} $name]} {
                puts "RAM_MARGIN $name [get_property $pin slack_min] [get_property $pin slack_max]"
            }
        }
        foreach pin [get_pins */D] {
            puts "D_MARGIN [get_full_name $pin] [get_property $pin slack_min] [get_property $pin slack_max]"
        }
    }
    foreach pin [get_pins hold*/X] {
        puts "ARC [get_full_name $pin] [get_property $pin slack_min]"
    }
    if {[info exists ::env(FIFO_PATHS)]} {
        foreach {label starts ends} $::env(FIFO_PATHS) {
            foreach kind {min max} {
                puts "FIFO_PREVIEW $label $kind"
                report_checks -from [get_pins $starts] -to [get_pins $ends] \
                    -path_delay $kind -group_path_count 128 -endpoint_path_count 1 \
                    -format full -digits 6 -no_line_splits
            }
        }
    }
    exit
}
report_worst_slack -min -digits 6
# A delay can feed several paths, including paths other than the
# worst one in the individual report. Record every possible endpoint.
if {[info exists ::env(HOLD_DESTINATIONS)]} {
    if {[info exists ::env(SRAM_SETUP)]} {
        puts "SETUP_BEGIN"
        # Include every read bit. Several bits can share one endpoint
        # but have very different wire loads on the two memory rows.
        foreach bit [get_pins *sram_*/A_DOUT*] {
            report_checks -through $bit -path_delay max -group_path_count 1 \
                -format full -fields {capacitance} -digits 6 -no_line_splits
        }
        report_checks -from [get_cells {lane*.sram_lo lane*.sram_hi}] -path_delay max \
            -group_path_count 1 -format full -fields {capacitance} -digits 6 -no_line_splits
        report_checks -from [get_cells {lane*.sram_lo lane*.sram_hi}] -to [get_pins *gate/GATE] \
            -path_delay max -group_path_count 4 -endpoint_path_count 1 \
            -format full -fields {capacitance} -digits 6 -no_line_splits
        # The same endpoint can be reached by two banks. Protect each
        # launch independently before perturbing the local routing.
        foreach bank [get_cells {lane*.sram_lo lane*.sram_hi}] {
            foreach sinks [list [get_pins */D] [get_pins *gate/GATE]] {
                report_checks -from $bank -to $sinks -path_delay max -group_path_count 48 \
                    -endpoint_path_count 12 -format full -fields {capacitance} -digits 6 -no_line_splits
            }
        }
        puts "SETUP_END"
    }
    if {[info exists ::env(OUTPUT_SETUP)]} {
        puts "OUTPUT_BEGIN"
        report_checks -to [get_ports uio_oe*] -path_delay max -group_path_count 1 \
            -format full -fields {capacitance} -digits 6 -no_line_splits
        puts "OUTPUT_END"
        puts "DATA_BEGIN"
        report_checks -to [get_ports uio_out*] -path_delay max -group_path_count 3 \
            -format full -fields {capacitance} -digits 6 -no_line_splits
        puts "DATA_END"
    }
    puts "SRAM_ELECTRICAL_BEGIN"
    report_check_types -max_slew -max_capacitance -violators -digits 6
    puts "SRAM_ELECTRICAL_END"
    foreach pin [get_pins hold*/X] {
        set ends {}
        foreach sink [get_fanout -from $pin -flat -endpoints_only -trace_arcs all] {
            lappend ends [get_full_name $sink]
        }
        puts "SINKS [get_full_name $pin] [join [lsort -unique $ends]]"
    }
}
foreach pin [get_pins hold*/X] {
    puts "PROBE [get_full_name $pin]"
    report_checks -through $pin -path_delay min -group_path_count 1 -sort_by_slack \
        -format full_clock -fields {input_pin} -digits 6 -no_line_splits
}
exit
