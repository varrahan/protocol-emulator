# SPDX-License-Identifier: Apache-2.0
# Limit the load seen by the SRAM pins after timing repair, which can
# remove earlier buffers. Keep the existing placement of the logic.
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
read_current_odb
set block [ord::get_db_block]

# Estimate span using physical pin positions, including the SRAM pin
# offset. The centre of a 784 um wide macro is a poor distance estimate.
proc read_branch {pin} {
    lassign [$pin getAvgXY] valid x y
    if {!$valid} {error "Unplaced SRAM output"}
    set xs [list $x]
    set ys [list $y]
    foreach term [[$pin getNet] getITerms] {
        if {[$term getId] == [$pin getId]} {continue}
        lassign [$term getAvgXY] valid u v
        if {!$valid} {error "Unplaced SRAM load"}
        lappend xs $u
        lappend ys $v
    }
    set fanout [expr {[llength $xs]-1}]
    set xmin [tcl::mathfunc::min {*}$xs]
    set xmax [tcl::mathfunc::max {*}$xs]
    set ymin [tcl::mathfunc::min {*}$ys]
    set ymax [tcl::mathfunc::max {*}$ys]
    set dx [expr {$xmax-$xmin}]
    set dy [expr {$ymax-$ymin}]
    set span [ord::dbu_to_microns [expr {$dx+$dy}]]
    # Reserve headroom for both wire and pin capacitance under the
    # 64 fF read-output limit. Fit the first branch close to the pin.
    if {$span < 280 && ($fanout < 2 || $span < 215) && ($fanout < 4 || $span < 150)} {
        return {}
    }
    set cx [expr {($xmax+$xmin)/2}]
    set cy [expr {($ymax+$ymin)/2}]
    return [list [ord::dbu_to_microns [expr {($x+$cx)/2}]] \
                 [ord::dbu_to_microns [expr {max($y+10000,($y+$cy)/2)}]]]
}

set resize {}
set isolate {}
set reads {}
foreach name {lane0.sram lane1.sram} {
    set inst [$block findInst $name]
    if {$inst eq "NULL"} {error "Missing $name"}
    foreach pin [$inst getITerms] {
        set pin_name [[$pin getMTerm] getName]
        if {[regexp {^A_DOUT\[([0-9]+)\]$} $pin_name -> bit]} {
            set point [read_branch $pin]
            if {[llength $point]} {
                dict set reads "[lindex [split $name .] 0]_$bit" [list "$name/$pin_name" $point]
            }
        }
        if {![regexp {^A_(DIN|BM|WEN|REN|ADDR)} $pin_name]} {continue}
        foreach term [[$pin getNet] getITerms] {
            if {[[$term getMTerm] getIoType] ne "OUTPUT"} {continue}
            set driver [$term getInst]
            set key [$driver getName]
            switch -- [[$driver getMaster] getName] {
                sg13cmos5l_a21oi_1 {dict set resize $key a21oi_2}
                sg13cmos5l_nand2_1 {dict set resize $key nand2_2}
                sg13cmos5l_a21o_1 {dict set resize $key a21o_2}
                sg13cmos5l_buf_2 {dict set resize $key buf_4}
                sg13cmos5l_o21ai_1 {lappend isolate $key}
                sg13cmos5l_a22oi_1 {
                    if {$name eq "lane0.sram" && $pin_name eq {A_ADDR[0]}} {
                        lappend isolate $key
                    }
                }
            }
        }
    }
}

proc pad_half_tx_input {block} {
    # The fast signoff corner exposes a very short host_sync[5] path
    # into the gated lane0.half_tx register. Pad only its D input,
    # keeping the host synchronizer itself and other consumers untouched.
    set qnet [$block findNet lane0.half_tx]
    if {$qnet eq "NULL"} {error "Missing half-duplex state net"}
    set regs {}
    foreach term [$qnet getITerms] {
        if {[[$term getMTerm] getName] eq "Q"} {lappend regs [$term getInst]}
    }
    if {[llength $regs] != 1} {error "Expected one half-duplex state register"}
    set reg [lindex $regs 0]
    set input_net [[$reg findITerm D] getNet]
    if {[llength [$input_net getITerms]] != 2 || [llength [$input_net getBTerms]]} {
        error "Expected an unshared half-duplex register input"
    }
    set data [get_nets -of_objects [get_pins "[$reg getName]/D"]]
    if {[llength $data] != 1} {error "Missing half-duplex data input"}
    lassign [$reg getLocation] x y
    puts "Padding half-duplex register [$reg getName]/D"
    insert_buffer -buffer_cell sg13cmos5l_dlygate4sd3_1 -net $data \
        -buffer_name hold_half_tx -net_name delayed_half_tx \
        -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
}

# Antenna repair adds diode inputs after fanout repair. Keep the diodes
# and split an overloaded data net at its remote loads. Include the new
# buffer input when dividing the load budget between the two branches.
proc split_diode_loads {block} {
    set candidates {}
    foreach inst [$block getInsts] {
        if {[[$inst getMaster] getName] ne "sg13cmos5l_antennanp"} {continue}
        set net [[$inst findITerm A] getNet]
        if {[$net getSigType] ne "SIGNAL" || [llength [$net getBTerms]]} {continue}
        if {[llength [$net getITerms]] > 9} {dict set candidates [$net getName] $net}
    }
    foreach name [lsort [dict keys $candidates]] {
        set net [dict get $candidates $name]
        set driver [$net getFirstOutput]
        lassign [$driver getAvgXY] valid x y
        if {!$valid} {error "Missing driver location on $name"}
        set loads {}
        foreach term [$net getITerms] {
            if {[$term getId] == [$driver getId]} {continue}
            lassign [$term getAvgXY] valid u v
            if {!$valid} {error "Missing load location on $name"}
            set pin "[[$term getInst] getName]/[[$term getMTerm] getName]"
            lappend loads [list [expr {abs($x-$u)+abs($y-$v)}] $u $v $pin]
        }
        set count [llength $loads]
        set n [expr {($count+1)/2}]
        if {$n > 8 || $count-$n+1 > 8} {error "Cannot split $name with one buffer"}
        set far [lrange [lsort -integer -decreasing -index 0 $loads] 0 [expr {$n-1}]]
        set pins [get_pins [lmap entry $far {lindex $entry 3}]]
        if {[llength $pins] != $n} {error "Missing loads on $name"}
        lassign [lindex $far end] dist u v
        puts "Splitting $name with $count loads after antenna repair"
        insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins $pins \
            -buffer_name fanout_antenna -net_name split_antenna \
            -location [list [ord::dbu_to_microns $u] [ord::dbu_to_microns $v]]
    }
}

global_route -start_incremental
split_diode_loads $block
pad_half_tx_input $block
foreach name [lsort [dict keys $resize]] {
    set driver [$block findInst $name]
    set cell "sg13cmos5l_[dict get $resize $name]"
    set strong [[ord::get_db] findMaster $cell]
    if {$strong eq "NULL"} {error "Missing SRAM data driver $cell"}
    puts "Increasing SRAM input driver $name to $cell"
    $driver swapMaster $strong
    if {[[$driver getMaster] getName] ne $cell} {error "Failed to resize driver"}
}
foreach key [lsort [dict keys $reads]] {
    lassign [dict get $reads $key] port point
    set net [get_nets -of_objects [get_pins $port]]
    if {[llength $net] != 1} {error "Missing SRAM data net for $port"}
    puts "Isolating SRAM read port $port"
    insert_buffer -buffer_cell sg13cmos5l_buf_4 -net $net \
        -buffer_name "readbuf_$key" -net_name "readnet_$key" -location $point
}
# This library has just one OAI21 size. Isolate shared mask and enable loads.
foreach name [lsort -unique $isolate] {
    set driver [$block findInst $name]
    set net [get_nets -of_objects [get_pins "$name/Y"]]
    if {[llength $net] != 1} {error "Missing SRAM input net for $name"}
    lassign [$driver getLocation] x y
    puts "Buffering SRAM input driver $name"
    if {[[$driver getMaster] getName] eq "sg13cmos5l_a22oi_1"} {
        # The address driver has one size. The isolating buffer meets
        # slow slew but also speeds up the path to the SRAM at fast PVT.
        insert_buffer -buffer_cell sg13cmos5l_dlygate4sd3_1 -net $net \
            -buffer_name hold_addr0 -net_name delayed_addr0 \
            -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
        set net [get_nets -of_objects [get_pins hold_addr0*/X]]
        if {[llength $net] != 1} {error "Missing address delay output"}
    }
    insert_buffer -buffer_cell sg13cmos5l_buf_2 -net $net \
        -buffer_name "maskbuf$name" -net_name "masknet$name" \
        -location [list [ord::dbu_to_microns $x] [ord::dbu_to_microns $y]]
}
detailed_placement
check_placement -verbose
global_route -end_incremental -allow_congestion
if {$::env(SRAM_BUS_GUIDES)} {
    source [file join [file dirname [info script]] sram_guides.tcl]
}
write_views
