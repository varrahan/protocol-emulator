# SPDX-License-Identifier: Apache-2.0
# Physical ECO for the two SNI launch stages in the SG13CMOS5L route.
# Run after CTS trim with incremental routing active. Keep all unedited
# instances fixed so their existing pin access and routing remain valid.
namespace eval sni_launch {
    variable movable {}
    proc invalidate {net} {
        if {$net eq "NULL" || [$net getSigType] ni {CLOCK SIGNAL} ||
            [llength [$net getBTerms]] || [$net getWireType] eq "FIXED"} {
            error "Refusing to reroute a protected net"
        }
        if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
    }
    proc net {name} {
        set n [[ord::get_db_block] findNet $name]
        if {$n eq "NULL"} {error "Unknown launch signal $name"}
        return $n
    }
    proc inst {name} {
        set i [[ord::get_db_block] findInst $name]
        if {$i eq "NULL"} {error "Unknown launch cell $name"}
        return $i
    }
    proc reconnect {name pin old new} {
        set term [[inst $name] findITerm $pin]
        if {$term eq "NULL" || [[$term getNet] getName] ne $old} {
            error "SNI launch path changed at $name/$pin, expected $old"
        }
        invalidate [$term getNet]
        invalidate [net $new]
        $term disconnect
        $term connect [net $new]
    }
    proc place {i x y} {
        variable movable
        $i setPlacementStatus PLACED
        $i setLocation [expr {$x*1000}] [expr {$y*1000}]
        dict set movable [$i getName] 1
    }
    proc size {name old new {x 0} {y 0}} {
        variable movable
        set i [inst $name]
        if {[[$i getMaster] getName] ne "sg13cmos5l_$old"} {error "Unexpected drive at $name"}
        foreach t [$i getITerms] {
            if {[[$t getMTerm] getSigType] in {SIGNAL CLOCK}} {invalidate [$t getNet]}
        }
        if {$old ne $new} {
            $i swapMaster [[ord::get_db] findMaster sg13cmos5l_$new]
            if {[[$i getMaster] getName] ne "sg13cmos5l_$new"} {error "Failed to size $name"}
        }
        if {$x} {place $i $x $y}
        dict set movable $name 1
    }
    proc logic {name type x y args} {
        set block [ord::get_db_block]
        set i [odb::dbInst_create $block [[ord::get_db] findMaster sg13cmos5l_$type] sni_$name]
        set wire [odb::dbNet_create $block $name]
        if {$i eq "NULL" || $wire eq "NULL"} {error "Duplicate SNI branch $name"}
        foreach pin {VDD VSS} {
            set supply [sni_net [inst _21858_] $pin]
            if {$supply ne "NULL"} {[$i findITerm $pin] connect $supply}
        }
        foreach {pin signal} $args {
            invalidate [net $signal]
            [$i findITerm $pin] connect [net $signal]
        }
        set out [expr {[string match "nor*" $type] ? "Y" : "X"}]
        [$i findITerm $out] connect $wire
        place $i $x $y
    }
    proc run {block} {
        variable movable
        if {[$block getDbUnitsPerMicron] != 1000} {error "Unexpected SNI layout units"}
        # Keep each inverter on the same packet gate. Remove the register
        # balancing delay from the four falling-edge launches only.
        foreach n {_25915__4388 _25913__4389} {
            reconnect $n A clknet_2_0__leaf_lane0.packet_clk_regs lane0.packet_clk
        }
        foreach n {_26395__4386 _26079__4387} {
            reconnect $n A lane1.packet_clk_regs lane1.packet_clk
        }
        size clkbuf_leaf_1_core_clk buf_2 buf_4
        size clkbuf_1_1_1_core_clk buf_2 buf_4

        # Factor the shared cancel terms locally. Keep the old branches
        # for all non-SNI loads. nor2b is !A & B_N.
        logic tx0_watch nor3_2 446 270 A _10151_ B _10165_ C _10125_
        logic tx0_running nor2b_2 379 414 A net1064 B_N tx0_watch
        logic tx0_drive and2_2 352 461 A tx0_running B net859
        reconnect _21858_ C _05210_ tx0_drive
        logic tx1_watch buf_4 1098 272 A _09330_
        logic tx1_active and3_2 990 349 A net1274 B net2016 C tx1_watch
        logic tx1_ok nor2_2 1025 373 A _09934_ B net1032
        logic tx1_drive and2_2 1020 436 A tx1_active B tx1_ok
        reconnect _21850_ A _04865_ tx1_drive

        # Use earlier, logically identical buffer taps at the muxes.
        foreach {name pin old new} {
            _28688_ B net1352 _11223_
            _25278_ S net1293 _13202_
            _25290_ B net1331 net1332
            _25270_ B net1331 net1332
            _25289_ B net1143 net1146
            _25217_ A net7017 net1506
            _31312_ A net2070 net2072
            _23507_ C net1502 net1506
            _25276_ A net1502 net1506
        } {reconnect $name $pin $old $new}
        foreach n {_20744_ _20572_ _16908_} {size $n nand2_1 nand2_2}
        foreach n {fanout2072 fanout1506} {size $n buf_1 buf_4}
        foreach n {fanout1458 wire937 fanout859} {size $n buf_2 buf_4}
        size fanout1332 buf_1 buf_2
        size max_cap938 buf_2 buf_8 760 343
        size wire498 buf_8 buf_8 983 415
        set fixed {}
        foreach i [$block getInsts] {
            if {[$i getPlacementStatus] eq "PLACED" && ![dict exists $movable [$i getName]]} {
                lappend fixed $i
                $i setPlacementStatus FIRM
            }
        }
        detailed_placement -incremental
        foreach i $fixed {$i setPlacementStatus PLACED}
        foreach name [dict keys $movable] {puts "SNI placement $name [[inst $name] getLocation]"}
    }
}
