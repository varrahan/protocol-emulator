; Mode 0 target at 60 MHz. Pin patterns are P3..P0, with active-low CS on P3.
.const SCK P0
.const MOSI P1
.const MISO P2
.const DEADLINE 60_000

.macro respond value
    load $value hit=reply
.endm

release:
    nop pins=zzzz sample=clear
    wait pins:0--0
    watch abort=1--- on_abort=release timeout=$DEADLINE on_timeout=deselect
    transfer source=edge clock=$SCK rx=$MOSI finish_on_sample=1

    ; A0..A3 use the low two command bits as the table index.
    dispatch 3 when=byte:0xfc:0xa0 hit=table miss=unknown
unknown:
    respond 0xff

    .align 4
table:
    respond 0x3c
    respond 0xa5
    respond 0xc3
    respond 0x5a

reply:
    ; Launch on falling edges, complete on rising edges.
    transfer source=edge mode=3 clock=$SCK tx=$MISO
deselect:
    wait pins:1--- hit=release
