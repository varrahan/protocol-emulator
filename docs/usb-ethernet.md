# Low-speed USB and 10 Mbit/s Ethernet at 60 MHz

This document records the preliminary transmit experiment with revision 3.
See [revision 4](packets.md) for the implemented engine and current examples.

## Recommendation

Start with a low-speed USB **device** and a 10BASE-T **media access controller (MAC) using an external serial PHY**.
Use the same programmable bit and frame operations for both. Keep address matching,
response selection, retries and application behavior in the 256-row programs.
Retain raw Manchester mode for waveform generation and experiments with other
biphase protocols. A cable-facing 10BASE-T implementation has substantially more
analog and timing risk.

This is an isolated feasibility experiment for the [Jane Street and Tiny Tapeout
challenge](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/).
Production [revision 3](architecture.md), the PVT constraints and the submission
are unchanged. The experiment covers digital waveforms, a PHY bus model and
a routed transmit block. Enumeration, interoperable network traffic and electrical
compliance remain open.

## What runs on the unmodified chip

One [channel](../src/protocol_channel.v) has four bidirectional pins, an independent
256 × 64 single-port program SRAM, four byte registers, a byte ALU, separate
eight-byte TX and RX queues, pin history, timed transfers, capture and a watchdog.
Both execute concurrently. Peer flags carry events. There is no shared packet RAM.
The host owns the dedicated input and output buses.

| Test on RTL and the submission netlist | Program size | Observed at the digital pins |
| --- | ---: | --- |
| USB DATA0 replay | 107 rows | Eight payload bytes with stuffing and precomputed CRC16, then end of packet. 4,240 clocks. |
| Simultaneous Ethernet replay on the second channel | 248 rows | Preamble, SFD and a 64-byte frame with a precomputed FCS. 3,456 clocks. Repeated byte runs use count loops. |
| Fixed USB IN token for address 0, endpoint 0 | 92 rows | Replied NAK 120 clocks after the SE0-to-J transition. Rejected a damaged token. One particular waveform at nominal timing. |
| Live Manchester loopback | 15 rows | Host supplied 144 packed half-bit bytes for a different frame. A second pin captured all 144 bytes with a fixed phase relationship. |
| Seven-wire serial PHY fixture | 13 TX + 11 RX | Sent and received distinct 72-byte streams in four clock phase and duty-cycle combinations. Host supplied and received complete bytes including framing. |

Row counts describe these examples. The 248-row replay trades space for simplicity.
The 15-row loop uses one FIFO byte every 24 clocks. The raw loopback uses the
same clock as the transmitter and has no independent timing recovery.
Other pin tests include ACK, two 11-bit IN fields, a zero-length DATA1 and an
all-ones eight-byte DATA1. The fixed IN test compares samples of one known
token, including its expected check bits. It does not compute a received CRC.

The host fixture runs much faster than a typical interactive driver. One command
takes four core cycles in this test. It takes two commands to enqueue, three to
check and read, plus two lane selects when servicing both directions. At
28 clocks per 48-clock byte pair there is room in the **ideal** host schedule.
An RP2350 PIO/DMA implementation still needs a throughput and jitter test. At
10 Mbit/s a full eight-byte FIFO buys 6.4 µs. Raw Manchester halves this to
3.2 µs. The existing MicroPython interface has no such throughput guarantee.

## What the transmit experiment changes

Each channel gets one independently gated serializer with a one-entry pending
register. A private extended instruction supplies 1–8 bits from the row or TX
register, selects a coding and CRC profile, flags covered fields and marks the
last word. A separate completion wait keeps the program from halting mid-frame.
No changes were made to the public assembler. P0/P1 in this trial are abstract
digital outputs. USB uses K/J/SE0 symbols. Manchester uses data plus valid.

| Tested transmit path | Rows | FIFO input for the example | What happens on the chip |
| --- | ---: | --- | --- |
| USB DATA0 | 20 | 8 payload bytes | SYNC and PID from rows, automatic CRC16, stuffing, NRZI and EOP |
| Ethernet replay with variable tail | 78 | Last 8 body bytes | Remaining fields from rows, CRC32 and Manchester |
| Ethernet stream | 17 | All 60 bytes from destination address through payload and pad | Program emits preamble and SFD, hardware appends FCS and emits half-bits |

The 17-row stream cuts host TX traffic from 144 to 60 bytes for the same
changing-payload frame, about 58%. The serial PHY fixture uses another path with
72 ordinary bytes and the existing hardware. The trial also sent two payload
variants from one program and generated both FCS values correctly. One
early prototype stopped driving on starvation but slept through the error.
The measured version wakes the execution gate on underrun and faults even
when the current predicate is false. The negative test checks both effects.

This is a narrow feasibility point. Bit periods are fixed to 40 or 6 cycles
and polynomial masks are selected from three presets. It covers TX only.
It has no PHY clock mode, programmable RX, independent full-duplex CRC in one
lane, automatic frame length checking, live packet RAM or Ethernet idle timing.
The trial reserves extended kind 7 and keeps the revision number unchanged.
Its binary images are private to the experiment. Productionizing it requires
versioning, malformed descriptor checks, cancellation and pin ownership tests.

## Timing and physical cost

**The two-channel transmit experiment passes 60 MHz at all three configured
corners after one targeted hold repair.** These are the measured worst
slacks in ns. The last two columns include all 17 integrated clock gates.

| Corner | Setup | Hold | Gate setup | Gate hold |
| --- | ---: | ---: | ---: | ---: |
| Fast, 1.32 V | +9.059719 | +0.036824 | +11.026383 | +0.255056 |
| Typical, 1.20 V | +6.969237 | +0.161594 | +8.019833 | +0.526496 |
| Slow, 1.08 V | +2.349571 | +0.436572 | +2.734522 | +0.991406 |

| Metric | Production | Both TX blocks with repair |
| --- | ---: | ---: |
| Utilization including both program memories | 29.9556% | 32.7283% |
| Sequential cells | 987 | 1159 |
| Clock gates | 15 | 17 |
| Clock buffers | 462 | 509 |
| Worst setup, ns | +1.678638 | +2.349571 |
| Worst hold, ns | +0.038530 | +0.036824 |

The first implementation missed fast hold by 17.1 ps. After fixing the
underrun wake-up logic and rerouting, the only remaining violation was
−5.96 ps from host_sync[3] into lane 0 SRAM A_DIN[3]. At the saved global
route checkpoint, I replaced one non-inverting buffer, wire1600, with a
non-inverting dlygate4sd1 delay cell. The repair script checks both the
driver and destination before changing it. The result above includes fresh
detailed routing, extraction and STA. Placement, clock latency and wire
changes affect slack, so differences in setup slack do not isolate the
cost of the new logic.

All three corners show zero setup and hold violations, zero total negative
slack, no residual unannotated nets after filtering and no fanout, transition
or capacitance violations. The router reported no remaining DRC or antenna
violations. Final OpenROAD connectivity checks passed on VPWR and VGND.
The project regression passed 35 RTL and 32 gate-level tests. The 32 ran
on the repaired pre-route netlist, verified against the final logic ignoring
physical fillers and antennas. The new protocol tests passed on both RTL and
the final functional netlists, five on production and six on the experiment.
This study stops at extracted timing, before full GDS DRC, LVS and TT precheck.

Both builds use the [same 8 × 4 floorplan and constraints](physical.md), a
16.666 ns period, 0.25 ns uncertainty, 0.95/1.05 derating and the same nominal
SPEF extraction model for the three characterized PVT views. Fast SRAM uses
−55 °C alongside standard cells at −40 °C. Typical and slow temperatures are
25 °C and 125 °C. The extracted timing results cover this core. Functional
gate simulations use zero-delay models. Neither result measures metastability,
pad timing, a Pmod, cables or analog behavior. Positive setup margin cannot
compensate for negative hold slack.

## Low-speed USB device path

At 1.5 Mbit/s, a bit is 40 core clocks. A byte before stuffing is 320 clocks.
The end of a packet drives SE0 for 80 clocks, then J for 40, then releases the
bus. Low-speed idle is D− high. Use a [low-speed transceiver](https://www.onsemi.com/pdf/datasheet/usb1t11a-d.pdf#page=3)
with appropriate D− pull-up, bus sensing, output enable, low-speed slew and
board protection. External digital logic can multiplex drive and sense pins
with break-before-make control. A simpler first board could allocate pins across
both lanes and add a selectable input map. Two simulated output pins alone
cannot attach to a USB cable. Keep electrical control fail-safe at reset and stop.

1. Recover J/K transitions. Reject invalid line states, recognize SYNC, remove
   the inserted zero after six ones and classify SE0 by duration. Distinguish
   EOP, low-speed keep-alive, reset and suspend. Sample near bit centers and
   correct phase on accepted transitions.
2. Check PID complement, 11 token bits and CRC5, then compare address and
   endpoint. Receive or send up to eight data bytes and check CRC16 over the
   payload. Commit RX bytes only after packet validation. Retain IN data through
   retries until the matching host ACK. Track DATA0/DATA1 independently.
3. Schedule responses relative to the observed SE0-to-J edge. The minimum is
   80 clocks. The 6.5-bit detachable-cable limit is 260 clocks and the captive
   cable limit is strictly below 300 clocks at the plug. Aim for 120 clocks
   or 2 µs, including receiver, program, transmitter and external delays.
   Respond locally. No host polling should sit on this path.
4. Start with endpoint zero, device and configuration descriptors, SET_ADDRESS,
   SET_CONFIGURATION and reset behavior. Then add one interrupt IN endpoint
   such as an HID button. Low speed permits control and interrupt transfers.
   No bulk or isochronous endpoint is needed. Test retransmission, malformed
   packets, duplicate OUT, address changes after the status stage and unplug.

See the [USB 2.0 specification, chapters 5, 7, 8 and 9](https://www.alsa-project.org/files/pub/manuals/usb/usb_20.pdf),
especially [§7.1.18](https://www.alsa-project.org/files/pub/manuals/usb/usb_20.pdf#page=196).
The transmitter accuracy allowed for a low-speed function is ±1.5%. Host and
hub sources have a tighter tolerance. The ±1.5% receive sweep below is a stress
case for a general emulator.

## Ethernet options

| Interface | Pin and clock consequences | Assessment |
| --- | --- | --- |
| 10 Mbit serial network interface (SNI) | TX_CLK, TX_EN, TXD, COL on lane 0. RX_CLK, RXD, CRS on lane 1. Separate 10 MHz clocks. | First choice. PHY handles link, line coding and clock recovery. Requires an SNI-capable PHY and an external configuration plan. |
| RMII | Seven signals with REF_CLK, TX_EN, TXD[1:0], CRS_DV and RXD[1:0], plus optional RX_ER. 50 MHz even at 10 Mbit/s. | Needs a source-synchronous interface and a safe crossing into 60 MHz. The existing two-stage pin sampler cannot reliably sample a 50 MHz clock. |
| Raw digital Manchester | Six clocks per bit and three per half-bit, approximately 50 ns. | TX is practical. RX needs a slicer, squelch and phase tracking. Cable operation adds link pulses, line driver, filtering, termination, magnetics and link management. |
| Four-bit MII | Two four-bit data buses alone exhaust all eight bidirectional pins. Clocks and controls still needed. | Requires a different pin allocation or an external adapter. |

The [TI DP83848-EP](https://www.ti.com/lit/ds/symlink/dp83848-ep.pdf#page=40)
is one example of SNI. Its [serial timing table](https://www.ti.com/lit/ds/symlink/dp83848-ep.pdf#page=22)
gives TX clock high times of 20–30 ns, 24.7 ns TX setup, and RX high/low times
of 35–65 ns. The fixture uses 100 ns clocks independent of the core, four
phase/duty combinations, RX data changing 10 ns after the falling edge and
checks TX at the setup deadline and at the next rising edge. The two modeled
PHY clocks have coincident rising edges. It assumes carrier marks the first
bit and uses a known byte count. COL, loss of carrier, SFD acquisition, real
duplex negotiation and MDIO management remain open for this fixture.
A Pmod controller or straps must handle configuration where supported. Do not
assume an eighth spare pin can handle both MDC and MDIO.

The [paired responder regression](../test/README.md#packet-checks) exercises
independent RX and TX clock drift with `sni_match` and `sni_reply` running
together. It varies frequency by up to ±100 ppm and shifts individual rising
edges by up to ±8 ns. Opposite offsets on consecutive edges can shorten a
bit by 16 ns. These are digital stress conditions chosen for the test.

### SNI launch and setup margin

See [full GDS and Ethernet verification](sni-gds.md) for the
latest sweep on the [hold-repaired route](sni-hold.md) and
[TX launch optimization](sni-tuned.md) for the baseline with jitter
and pad skew. The comparison below covers the earlier change from
rising-edge to falling-edge launch at nominal core duty.

The [packet engine](../src/packet_engine.v) samples TX_CLK through two
flip-flops. The falling edge of the gated packet clock registers TXD and
TX_EN after a synchronized tick. The following rising edge advances the
serializer and CRC for the same tick. This moves launch forward by half
a core cycle (8.333 ns at the test period). The final FCS bit stays on
the pins until the next tick. A single mux selects the lane 0 TX_EN
output enable to avoid a brief pulse during the handoff to the transmitter.

The [competition FAQ](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/)
estimates a 10 ns pad and mux round trip. The sweep adds 5 ns to the
incoming clocks, data and carrier, and 5 ns to returning data and enables.
This preserves the effect of input delay on synchronizer phase. The
previous rising-edge design missed 992 setup deadlines in 502 replies
with this model. Without the extra delay its worst margin was +6.277 ns.

The revised post-route design passed all 2,106 exchanges using the same
external waveforms. Each corner covered 76 valid phase pairs and two
rejection cases per RX/TX pulse-width combination, with nine combinations
in total. All 2,052 PINGs returned the expected PONG and CRC-32
(`2B 17 04 62` in wire order) both 24.7 ns before the TX edge and at the
edge. All 27 corrupt frames and 27 valid DROP frames stayed silent. There
were no extra enable pulses or setup violations, including pin release.

| Logic corner | Shortest TX stability | Previous PHY margin | New PHY margin | Core setup slack | Core hold slack |
| --- | ---: | ---: | ---: | ---: | ---: |
| Slow, 1.08 V, 125 °C | 30.502 ns | −3.733 ns | +5.802 ns | +0.285 ns | +0.141 ns |
| Typical, 1.20 V, 25 °C | 31.140 ns | −2.569 ns | +6.440 ns | +1.897 ns | +0.219 ns |
| Fast, 1.32 V, −40 °C | 31.505 ns | −1.909 ns | +6.805 ns | +2.812 ns | +0.065 ns |

The tightest setup window occurred during the preamble when adjacent
+8 ns and −8 ns TX offsets shortened a period to 84.000 ns. Relative
to RTL, the first reply bit appeared one TX edge earlier in 26 cases
and one later in 30. All sampled bytes and CRC decisions agreed.

OpenSTA checked 2,298 endpoints per corner at a 16.666 ns core period.
The gate sweep used the extracted nominal parasitics and separate SDF
delays for each corner. The fast SRAM library uses −55 °C. The short
[regression](../test/README.md#packet-checks) replays 15 cases with the
10 ns estimate by default. Board delay, pad skew, analog metastability
and core clock jitter or duty-cycle error remain outside the model.

A practical first MAC should detect preamble and SFD, filter destination,
track length, pad short packets, generate and check FCS and enforce at least
[96 bit times of transmit gap](https://docs.amd.com/r/en-US/tri_mode_ethernet_mac/Frame-Transmission-and-Interframe-Gap)
or 576 clocks. Support a specified duplex configuration. Half-duplex needs
carrier sense, collision handling, jam and retry backoff. The
[ordinary untagged frame](https://ww1.microchip.com/downloads/en/DeviceDoc/60001155D.pdf#page=44)
spans 64–1518 bytes including FCS, excluding eight bytes of preamble and SFD.
A minimum frame takes 57.6 µs to transmit plus 9.6 µs for the gap. Start with
a custom EtherType echo, then an ARP responder. No TCP/IP stack is required.
A real cable front end can be seen in the [TI PHY description](https://www.ti.com/lit/ds/symlink/tlk100.pdf#page=26).

## Receiver timing experiment

A separate Python model quantizes transitions to 60 MHz at 32 initial phases.
It starts with an identified first edge, no analog noise and a known frame
boundary. Each sweep uses a repeatable sequence of positive or negative edge
offsets. A fixed schedule is compared with re-centering at NRZI transitions or
valid Manchester mid-bit edges. The latter accepts midpoints 5–7 ticks apart
and ignores boundary edges at 2–4 ticks.

| Digital stimulus | Fixed timing | With tracking |
| --- | ---: | ---: |
| USB 96 bits before stuffing, ±15,000 ppm, zero edge offset | 0/32 at each extreme | 32/32 at each extreme |
| Ethernet 12,208 bits, ±100 ppm, ±8 ns edge offsets | 0/32 at each extreme | 32/32 at each extreme |
| Same Ethernet case with ±9 ns offsets | 0/32 at each extreme | 0/32 at each extreme |

These are examples of a specific quantizer's failure mode. The offsets are
injected stresses. They do not predict the jitter tolerance of a real receiver. USB stuffing bounds
the normal edge spacing to seven bits, so ±1.5% drifts about 4.2 clocks
between corrections. The Ethernet case shows the risk of classifying edges
three clocks apart. Real receiver qualification must also cover acquisition,
missing and extra edges, glitches, false locks, metastability and EOP.

## Hardware priorities for a production revision

1. **Streaming shifter and CRC per lane.** Reuse the existing FIFO paths and
   allow timed or external-edge operation. Issue one start descriptor and
   refill a pending word in parallel. Support LSB/MSB order, 1–8 valid bits,
   programmable periods, NRZ bypass, NRZI and Manchester. Keep a registered
   CRC state per active direction with selectable width, taps, seed, reflection,
   final XOR, bit coverage and append/check behavior. One feedback update per
   logical bit is sufficient. Skip stuffing bits. Expose errors to programs.
2. **Receive timing and event matching.** Reuse the pin history and counters.
   Add a registered early/late window, transition-driven phase correction,
   run-length insert/remove, sync-word search, field masks and a programmable
   response deadline. Use one lane per SNI direction. USB can reuse TX and
   RX resources in half duplex. Keep protocol policy in ordinary rules.
3. **Packet retention and commit.** Start with two eight-byte banks for USB
   so invalid data can be discarded and an IN reply replayed. For Ethernet,
   explore two 128-byte windows for headers and short packets. Reserving 32
   of the 256 existing 64-bit rows per channel gives 256 bytes but needs
   single-port arbitration, a prefetch register, a valid program bound and
   read/write protection. Long frames still need streaming or additional RAM.
   A 16-bit length counter avoids the eight-bit loop limit.

Keep the gated local blocks independent. Register descriptors before decode,
keep CRC feedback and phase comparisons out of the SRAM address path and
wake on reset, stop, preemption, pending work and errors. Measure each increment
with the same extracted timing and clock-gate checks. Validate new hold paths
after CTS, then run full physical verification and board tests before claiming
support. No area or timing of the proposed additional RX or RAM blocks is
included in the trial.

Local reproducibility files are in `test/output/wire-study/` and
`test/output/wire-study.zip` in this checkout. They include the private
RTL, binary programs, test fixture, phase sweep, build commands and raw timing
tables. Generated experiment files are ignored by Git.
