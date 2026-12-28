; Channel 1, SPI mode 0 at 5 MHz. Discard MISO to leave RX1 empty.
nop pins=1z00
ready: pull when=tx
transfer first=6 second=6 clock=P0 tx=P1 select=P3
wait after:6 pins=1--- hit=ready
