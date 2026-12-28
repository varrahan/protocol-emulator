# SPDX-License-Identifier: Apache-2.0
# Check the existing database as-is. In particular, do not global_connect
# here: it would change the connectivity we are supposed to verify.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_db $::env(CURRENT_ODB)
set block [ord::get_db_block]
set failures {}
foreach {rail type ports} {VPWR POWER {VDD! VDDARRAY!} VGND GROUND {VSS!}} {
    set net [$block findNet $rail]
    if {$net eq "NULL" || [$net getSigType] ne $type ||
        ![llength [$net getBTerms]] || ![llength [$net getSWires]]} {
        error "Missing supply net, terminal or special wiring for $rail"
    }
    foreach name {lane0.sram_lo lane0.sram_hi lane1.sram_lo lane1.sram_hi} {
        set macro [$block findInst $name]
        if {$macro eq "NULL"} {error "Missing memory $name"}
        foreach port $ports {
            set pin [$macro findITerm $port]
            if {$pin eq "NULL" || [$pin getNet] eq "NULL" ||
                [[$pin getNet] getId] != [$net getId]} {
                error "Expected $name/$port on $rail"
            }
        }
    }
    set report [file join $::env(STEP_DIR) $rail-grid-errors.rpt]
    if {[catch {check_power_grid -net $rail -error_file $report} reason]} {
        puts stderr "Power grid check failed on $rail ($reason)"
        lappend failures $rail
    }
}
if {[llength $failures]} {error "Disconnected power grid: $failures"}
exit
