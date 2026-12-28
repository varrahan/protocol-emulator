# SPDX-License-Identifier: Apache-2.0
# Map the lane 0 TX_EN output-enable selector into one IHP mux. In the
# decomposed form two copies of the select arrive at different times and
# can pulse OE even with both data inputs low. Match the actual cell
# functions and shared select, never synthesis-generated instance numbers.
proc sni_net {cell pin} {
    return [[$cell findITerm $pin] getNet]
}
proc sni_driver {net} {
    return [[$net getFirstOutput] getInst]
}
proc map_sni_oe {block} {
    set output [[$block findBTerm {uio_oe[2]}] getNet]
    set last [sni_driver $output]
    while {[string match sg13cmos5l_buf_* [[$last getMaster] getName]]} {
        set output [sni_net $last A]
        set last [sni_driver $output]
    }
    if {[string match sg13cmos5l_mux2_* [[$last getMaster] getName]]} {return}
    if {[[$last getMaster] getName] ne "sg13cmos5l_a21oi_2"} {
        error "Unexpected SNI output selector"
    }
    # Y = !(!local & sel | !(packet | buf(sel))) = sel ? local : packet.
    set sel [sni_net $last A2]
    set not_local [sni_net $last A1]
    set middle [sni_net $last B1]
    set inv [sni_driver $not_local]
    set first [sni_driver $middle]
    if {[[$inv getMaster] getName] ne "sg13cmos5l_inv_1" ||
        [[$first getMaster] getName] ne "sg13cmos5l_nor2_2" ||
        [llength [$middle getITerms]] != 2} {error "Unexpected SNI mux inputs"}
    set local [sni_net $inv A]
    set branch [sni_net $first A]
    set packet [sni_net $first B]
    set buf [sni_driver $branch]
    if {![string match sg13cmos5l_buf_* [[$buf getMaster] getName]] ||
        [[sni_net $buf A] getId] != [$sel getId]} {error "SNI selects differ"}

    # The adjacent cells free 6.72 um for a 5.28 um mux in the same row.
    lassign [$first getLocation] x y
    lassign [$last getLocation] u v
    set orient [$first getOrient]
    set master [[ord::get_db] findMaster sg13cmos5l_mux2_2]
    if {$y != $v || $orient ne [$last getOrient] || [[$first getBBox] xMax] != $u ||
        [[$last getBBox] xMax] - $x < [$master getWidth]} {error "No SNI mux site"}
    foreach net [list $local $not_local $packet $sel $branch $middle $output] {
        if {[$net getSigType] ne "SIGNAL" || [llength [$net getBTerms]] ||
            [$net getWireType] eq "FIXED"} {error "Protected SNI net [$net getName]"}
        if {[$net getWire] ne "NULL"} {odb::dbWire_destroy [$net getWire]}
    }
    set mux [odb::dbInst_create $block $master sni_oe_mux]
    $mux setOrient $orient
    $mux setLocation $x $y
    $mux setPlacementStatus PLACED
    foreach pin {VDD VSS} {
        set supply [sni_net $last $pin]
        if {$supply ne "NULL"} {[$mux findITerm $pin] connect $supply}
    }
    puts "Mapping [$first getName] and [$last getName] to one SNI output-enable mux"
    odb::dbInst_destroy $first
    odb::dbInst_destroy $last
    odb::dbNet_destroy $middle
    foreach pin {A0 A1 S X} net [list $packet $local $sel $output] {
        [$mux findITerm $pin] connect $net
    }
}
