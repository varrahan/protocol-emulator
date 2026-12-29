# SPDX-License-Identifier: Apache-2.0
# Use LibreLane's detailed router and repair antennas in the same OpenROAD
# session. Later ECOs lock selected wires and depend on the repaired layout.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
source $::env(SCRIPTS_DIR)/openroad/common/set_routing_layers.tcl
source $::env(SCRIPTS_DIR)/openroad/common/drt.tcl
drt_ndr

set route_args [list -droute_end_iter $::env(DRT_OPT_ITERS) -or_seed $::env(DRT_SEED) -verbose 1]
if {$::env(DRT_SAVE_SNAPSHOTS)} {
    set_debug_level DRT snapshot 1
    detailed_route_debug -snapshot_dir $::env(STEP_DIR)
}
if {[info exists ::env(DRT_SAVE_DRC_REPORT_ITERS)]} {
    lappend route_args -drc_report_iter_step $::env(DRT_SAVE_DRC_REPORT_ITERS)
} elseif {$::env(DRT_SAVE_SNAPSHOTS)} {
    lappend route_args -drc_report_iter_step 1
}
drt_run 0 {*}$route_args

set diode [lindex [split $::env(DIODE_CELL) "/"] 0]
set repair_args [list $diode -ratio_margin $::env(DRT_ANTENNA_REPAIR_MARGIN)]
append_if_flag repair_args GRT_ALLOW_CONGESTION -allow_congestion
for {set i 1} {$i <= $::env(DRT_ANTENNA_REPAIR_ITERS)} {incr i} {
    if {![log_cmd check_antennas]} {break}
    if {![log_cmd repair_antennas {*}$repair_args]} {break}
    drt_run $i {*}$route_args
}
write_views
