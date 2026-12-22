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

# Advance each SRAM clock to reduce hold padding on the wide write bus
# and give the SRAM read path more setup time.
set block [ord::get_db_block]
# All characterized FIFO layouts have independent final SRAM chains.
# Check the gate count and branch topology before changing their latency.
set stores 0
foreach inst [$block getInsts] {
    if {[string match *.store_gate [$inst getName]]} {incr stores}
}
if {$stores ni {4 8 16}} {error "Unexpected FIFO clock tree with $stores store gates"}
set sram0 [[$block findInst lane0.sram] findITerm A_CLK]
set sram1 [[$block findInst lane1.sram] findITerm A_CLK]
if {[[$sram0 getNet] getId] == [[$sram1 getNet] getId]} {
    error "Recharacterize shared SRAM clock branch"
}
foreach lane {lane0 lane1} {
    # With the four packet banks the two SRAM chains have six
    # private stages each. Keep two on lane 0 and three on lane 1.
    set advance [expr {$stores == 4 && $lane eq "lane1" ? 3 : 4}]
    trim_latency [[$block findInst $lane.sram] findITerm A_CLK] $advance
    # The shared leaf branches now lack independent removable stages.
    if {$stores == 4} {continue}

    # Follow the characterized branch and leaf in each clock tree.
    # Two banks group execution with RX. Four move the SRAM branch
    # from the loader to a timing leaf.
    set branch [expr {$stores == 8 ? "exec_gate" : "context_gate"}]
    set tap [expr {$stores == 16 ? "timing_gate" : "loader_gate"}]
    set leaf [clock_driver [[$block findInst $lane.$tap] findITerm CLK] clkbuf_leaf_*]
    if {$leaf eq "NULL"} {error "Missing $lane.$tap clock leaf"}
    set branch_pin [[$block findInst $lane.$branch] findITerm CLK]
    trim_latency $branch_pin 2
    trim_latency [$leaf findITerm A] 1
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
trim_latency [lindex $inputs 0] 2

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
