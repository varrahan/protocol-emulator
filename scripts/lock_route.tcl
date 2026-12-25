# SPDX-License-Identifier: Apache-2.0
# Setting the dbNet flag alone leaves ROUTED path records in the wire.
# Replay OpenROAD's detailed paths with FIXED records, including the
# per-layer non-default rules, pin extensions, vias and minimum-area patches.
proc lock_route {net rects} {
    set wire [$net getWire]
    if {$wire eq "NULL" || [$net getSigType] ne "CLOCK"} {error "Expected routed clock"}
    set d [odb::new_dbWireDecoder]
    set e [odb::new_dbWireEncoder]
    $d begin $wire
    $e begin $wire
    while {[set op [$d next]] != $::odb::dbWireDecoder_END_DECODE} {
        if {$op == $::odb::dbWireDecoder_PATH} {
            set layer [$d getLayer]
            if {[$d peek] == $::odb::dbWireDecoder_RULE} {
                $d next
                $e newPath $layer FIXED [$d getRule]
            } else {
                $e newPath $layer FIXED
            }
        } elseif {$op == $::odb::dbWireDecoder_POINT} {
            $e addPoint {*}[$d getPoint]
        } elseif {$op == $::odb::dbWireDecoder_POINT_EXT} {
            $e addPoint {*}[$d getPoint_ext]
        } elseif {$op == $::odb::dbWireDecoder_TECH_VIA} {
            $e addTechVia [$d getTechVia]
        } elseif {$op == $::odb::dbWireDecoder_RECT} {
            if {[llength $rects] < 4} {error "Missing clock patch"}
            $e addRect {*}[lrange $rects 0 3]
            set rects [lrange $rects 4 end]
        } else {
            error "Unexpected clock wire record $op"
        }
    }
    if {[llength $rects]} {error "Unmatched clock patches"}
    $e end
    odb::delete_dbWireEncoder $e
    odb::delete_dbWireDecoder $d
    $net setWireType FIXED
}
