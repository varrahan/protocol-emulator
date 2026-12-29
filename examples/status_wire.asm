; Encode RX0 -> TX1 status on P0, idle low. Sync 48 high + 16 low.
; MSB first, each 32-clock cell has a reference pulse and an optional data pulse.
    nop pins=---0
ready:
    pull when=tx pins=---1
    set_count 8 when=after:48 pins=---0
    wait after:15 hit=bit
bit:
    nop pins=---1
    wait after:8 pins=---0
    wait after:8 send=msb:P0
    dec when=after:8 pins=---0
    wait after:6
    nop when=count hit=bit miss=ready
