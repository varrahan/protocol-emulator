# SPDX-License-Identifier: Apache-2.0
# A larger gate area at the input reduces the antenna diode count on
# this long net. CTS_ROOT_BUFFER also controls many gated leaf cells,
# so changing it globally would waste power and change the skew.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb

set port [[ord::get_db_block] findBTerm $::env(CLOCK_PORT)]
if {$port eq "NULL"} {error "Missing primary clock port $::env(CLOCK_PORT)"}
set roots {}
foreach pin [[$port getNet] getITerms] {
    set inst [$pin getInst]
    # The other path begins with a CTS latency-balancing delaybuf.
    if {[string match clkbuf_* [$inst getName]]} {
        lappend roots $inst
    }
}
if {[llength $roots] != 1} {error "Expected exactly one primary CTS buffer"}
set root [lindex $roots 0]
if {[[$root getMaster] getName] ne "sg13cmos5l_buf_2"} {
    error "Unexpected CTS input master on [$root getName]"
}
set target [[ord::get_db] findMaster sg13cmos5l_buf_8]
if {$target eq "NULL"} {error "Missing IHP x8 buffer"}
puts "Resizing [$root getName] on $::env(CLOCK_PORT) from x2 to x8"
$root swapMaster $target
if {[[$root getMaster] getName] ne "sg13cmos5l_buf_8"} {error "Clock resize failed"}

# Find the upstream x2 driver. The last buffer can feed several sinks,
# but the delay cells we remove must each have exactly one load.
proc clock_driver {pin pattern {single 0}} {
    set net [$pin getNet]
    if {$net eq "NULL" || [llength [$net getBTerms]] ||
        ($single && [llength [$net getITerms]] != 2)} {return "NULL"}
    foreach term [$net getITerms] {
        set inst [$term getInst]
        if {[[$term getMTerm] getName] eq "X" &&
            [string match $pattern [$inst getName]] &&
            [[$inst getMaster] getName] eq "sg13cmos5l_buf_2"} {
            return $inst
        }
    }
    return "NULL"
}

proc trim_latency {sink n} {
    set last [clock_driver $sink delaybuf_*]
    if {$last eq "NULL"} {error "Missing final delay driver"}
    set load [$last findITerm A]
    for {set i 0} {$i < $n} {incr i} {
        set inst [clock_driver $load delaybuf_* 1]
        if {$inst eq "NULL"} {error "Short CTS chain to [[$sink getInst] getName]"}
        set net [$load getNet]
        set prev [[$inst findITerm A] getNet]
        puts "Removing [$inst getName] from the latency chain for [[$sink getInst] getName]"
        $load disconnect
        $load connect $prev
        odb::dbInst_destroy $inst
        odb::dbNet_destroy $net
    }
}

# Each SRAM is now the only output of a dedicated integrated gate.
# Keep those local gated branches intact.
set block [ord::get_db_block]
foreach lane {lane0 lane1} {
    foreach half {lo hi} {
        set ram [$block findInst $lane.sram_$half]
        set gate [$block findInst $lane.sram_${half}_gate]
        if {$ram eq "NULL" || $gate eq "NULL"} {error "Missing SRAM or gate on $lane $half"}
    }
}

# The other branch directly on the external clock drives the always-on
# register tree. Keep its final driver and leave the gated subtrees alone.
set inputs {}
foreach inst [$block getInsts] {
    if {![string match clkbuf_regs_* [$inst getName]]} {continue}
    set pin [$inst findITerm A]
    set start $pin
    while {[set prev [clock_driver $start delaybuf_* 1]] ne "NULL"} {
        set start [$prev findITerm A]
    }
    if {[[$start getNet] getId] == [[$port getNet] getId]} {lappend inputs $pin}
}
if {[llength $inputs] != 1} {error "Expected one always-on clock delay chain"}
# Shorten the continuously switching synchronizer branch before hold
# repair, so paths from these flops are repaired with their new latency.
trim_latency [lindex $inputs 0] 6

# The IHP CTS buffers have an eight-load limit. Fail before routing if
# spacing or cluster changes leave an overloaded clock branch.
foreach inst [$block getInsts] {
    if {![string match clkbuf_* [$inst getName]]} {continue}
    set net [[$inst findITerm X] getNet]
    set fanout [expr {[llength [$net getITerms]] - 1}]
    if {$fanout > 8} {error "Clock driver [$inst getName] has $fanout loads"}
}

detailed_placement
check_placement -verbose
write_views
