# SPDX-License-Identifier: Apache-2.0
# A reclaimed four-site tie can turn a small gap into a large decap.
# First place a passive two-site spacer in the middle of the gap. Leave
# both outer sites available to the normal decap and filler pass.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
set block [ord::get_db_block]
set master [[ord::get_db] findMaster sg13cmos5l_fill_2]
set tie [[ord::get_db] findMaster sg13cmos5l_tiehi]
set diode [[ord::get_db] findMaster sg13cmos5l_antennanp]
if {[$block getDbUnitsPerMicron] != 1000 || [$master getWidth] != 960 ||
    [$diode getWidth] != 1440 || [$diode getHeight] != [$master getHeight] ||
    [$tie getWidth] != 1920 || [$tie getHeight] != [$master getHeight]} {
    error "Unexpected reset spacer geometry"
}
set f [open [file join $::env(STEP_DIR) freed.txt] r]
set count 0
while {[gets $f record] >= 0} {
    lassign $record x y side
    set cell [odb::dbInst_create $block $master RESET_GAP_[incr count]]
    $cell setOrient $side
    $cell setLocation [expr {$x + [$master getWidth] / 2}] $y
    $cell setPlacementStatus PLACED
    $cell setSourceType DIST
}
close $f
puts "Placed $count passive reset spacers"
check_placement -verbose
filler_placement [concat $::env(DECAP_CELLS) $::env(FILL_CELLS)]
check_placement -verbose
write_views
