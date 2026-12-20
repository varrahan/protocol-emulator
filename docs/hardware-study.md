# Revision 2 hardware experiments

This historical study predates the [implemented revision 3](architecture.md).
See the [revision 3 measurements](physical.md) for current timing and power.

**Recommendation.** Give each channel its own programmable transfer unit,
shared by the protocols that run there. Suppress redundant SRAM reads.
Keep time-critical state local and share storage where the deadline allows.
The [post-route comparison](#post-route-timing-at-60-mhz) explains why
the first candidate keeps the existing clock tree strategy.

The revision 2 channel evaluated a 64-bit rule every
clock. Its sample, shift, drive and byte operations can already happen on one
edge. The four-register ALU can incorporate the last received bit into a sum
without a separate load. The clearest opportunity is repeated work on the same
row. A running revision 2 channel re-read its SRAM even when the row, outputs
and data do not change.

## Where to put each block

Keep one independent timing and data path per four-pin channel. Share each path
across protocols by configuring it at run time. Reserve cross-channel sharing
for work with a bounded service time and enough buffering to absorb contention.

| Function | Revision 2 | Recommended hardware and ownership |
| --- | --- | --- |
| Serialization, word count, direction | Byte shifters in either direction. The program chooses each shift, drives pins and maintains an 8-bit loop counter | Local two-phase transfer unit. Reuse the shifters. Count bits, select drive and sample phases separately and report completion |
| Timing and synchronization | A 16-bit row age and independent 16-bit WATCH deadline. Edge history follows two synchronization stages | Local phase counters first. Then add external-edge operation, adjustable sample offset and fractional ticks for awkward baud rates |
| Pin control and arbitration | Four independent drive enables per channel, static low/high/release and open-drain serial TX. The I²C example polls SCL after release | Keep output ownership local. Add a wait for observed clock high, explicit turnaround and a masked comparison of released versus observed data only during arbitration. Exclude ACK slots |
| Input qualification and pulse width | Current and previous samples plus a one-shot abort and deadline. No history queue | Per-channel edge timestamp, minimum pulse filter, optional midpoint vote and sticky overrun. Can share one free-running timestamp counter with local captures |
| Framing, address and sequence detection | Pin/byte masks, dispatch, equality flag and peer marker. Framing is programmed | Reuse masks. A sliding window with a valid-bit count can recognize a preamble across byte boundaries. Keep command policy in the table |
| Integrity | The ALU supports XOR, addition, comparison, save and restore. It has no streaming parity or polynomial recurrence | One programmable parity/CRC update per accepted payload bit per channel. Select width, polynomial, shift order, seed and final XOR. Preserve separate state for simultaneous flows |
| Line coding, stuffing, clock recovery | The program schedules individual edges. There is no autonomous decoder or bit recovery | Later, add selectable NRZI, stuffing and Manchester logic. Recover sampling phase from observed transitions. Keep symbol state local |
| Buffering and flow control | Eight TX and eight RX bytes per channel. PUSH faults on overflow and PULL on underflow | Preserve local queues. A longer offload should request/reserve data at a legal boundary or fault explicitly. Share optional bulk packet or response memory behind registered request/response ports |
| Transaction state and replies | Two private 256-row rule stores, four byte registers per channel, markers and guards | Retain the ALU for state, counters, command interpretation and exceptions. Keep a local cached reply for the next mandatory edge |

The I²C clock wait and arbitration comparison have different purposes. A held
clock postpones progress, while an unexpected zero during arbitration can end
the controller's right to transmit. See [NXP UM10204, sections 3.1.7–9](https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/other/18306/1/UM10204_I2CSpec.pdf?inline=true).

## Proposed data flow

```text
                      Rule engine + byte ALU
                   configure / start     ▲ done / fault
                          │              │
   pin history → qualifier + edge timer ─┴──→ phase / bit counter
          │                                        │
          │             one channel                │ shift / sample
          ▼                                        ▼
    RX decode → unstuff → RX shifter + integrity → RX queue
    TX driver ← encode  ← stuff ← TX shifter + integrity ← TX queue
          ▲
       release on reset, stop, fault, abort or timeout

   Optional shared packet storage ↔ registered ports at the queue boundary
```

A transfer descriptor should describe pin roles, two phase lengths, bit order,
word length, sample offset and completion behavior. Ordinary rules remain
available at every boundary. Hardwire the repeatable work and preserve
unusual starts, gaps, parity choices and replies in the program.

**Control and latency.** The simplest experiment parks the rule PC while
a burst runs. The existing WATCH pin abort wins over the deadline, which
wins over a normal transfer edge. A preemption releases outputs and cancels
the edge. START still primes the SRAM, loader writes remain enabled and a
taken handler must fetch immediately. Host STOP and reset retain priority.
A shared resource request must finish before any pin transition that
depends on the result. A local register avoids that dependency.

For a continuous mode, latch the next descriptor before the current word
finishes and reserve FIFO space. A queued successor could permit ALU work
on the previous word while the following word shifts. The trial below
blocks the sequencer during a burst. It demonstrates offload and code
compression. Concurrent execution and continuous multiword operation
remain future work.

## What the isolated trials measured

Three experimental RTL variants use the same 8 × 4 outline, IHP SRAMs, pin
placement, clock, placement settings and signoff SDC as [revision 2](physical.md).
Production RTL, opcodes, bitstreams and submission files are unchanged.

1. **Read suppression.** Deassert A_MEN on a non-preempted predicate miss
   whose miss address equals PC. The IHP functional model holds the previous
   output. Continue to advance time and sample pins every cycle. A matched
   self-loop still reads, since it can perform useful side effects.
2. **Transfer.** Add a repeat unit to each channel on top of read suppression.
   One experimental descriptor supplies two 12-bit phase durations, 1–8
   bits, clock polarity, sample phase, clock and data pin indices, bit order
   and independent clock, TX and RX enables. It uses the held SRAM output
   and existing shifters. For phase zero the preceding rule launches the
   first bit. The final trailing edge never launches an extra bit.
3. **Loader clock gate.** Add one IHP integrated clock gate per channel to
   the 60-bit partial program word. Open it on reset, clear and a valid append.
   Keep command capture, reset control, pin synchronizers, guard logic, TX/RX
   traffic and the execution clock live. The functional gate model produced
   one loader clock pulse for CLEAR and 80 for five 64-bit rows loaded in
   nibbles. Neither loader pulsed in the following 1,000 system cycles. A
   sustained reset or deselection holds these gates open by design.

### Program size and memory activity

Each entry in the three right columns is **program rows / enabled SRAM reads**
for one channel. The simulated group starts at the ready row and ends on its
next visit. It excludes programming, the initial START fetch and one-time
pin setup. Idle uses a fixed 1,000-cycle observation. The clock-gated variant
has the same access counts as Transfer.

| Workload | Clocks | Revision 2 | Read suppression | Transfer |
| --- | ---: | ---: | ---: | ---: |
| SPI, 5 MHz, one full-duplex byte with CS gap | 104 | 20 / 104 | 20 / 19 | 5 / 4 |
| UART TX, 115200 baud, 8N1 | 5,211 | 12 / 5,211 | 12 / 11 | 6 / 5 |
| I²C write, 400 kHz, address and one byte ACKed | 3,006 | 82 / 3,006 | 82 / 81 | 82 / 81 |
| I²C write, 100 kHz, address and one byte ACKed | 12,006 | 82 / 12,006 | 82 / 81 | 82 / 81 |
| UART waiting for TX data | 1,000 | 12 / 1,000 | 12 / 0 | 12 / 0 |

The SPI test drives two simultaneous transfers in each of the four modes.
The shorter UART TX image uses local P1 in the trial and checks every bit
boundary. I²C retains its original open-drain program and waits on observed
SCL, so its read savings all come from suppression. The fixed-rate transfer
unit cannot safely replace those waits. The measured byte intervals stay
unchanged. To increase sustained payload rate, the next step is to overlap
FIFO refill and drain at word boundaries where a device allows continuous
clocking.

### Dynamic energy and clocking

The typical SRAM Liberty file assigns 49.6340 pJ to an A_CLK rising edge
on a read and 0.3104 pJ to a disabled edge with REN high and WEN low. At
60 MHz, its internal clock-associated contribution per active program bank
in mW is `0.06 × (0.3104 + (49.6340 − 0.3104) × reads / clocks)`.
For the SPI interval this gives 2.978, 0.559 and 0.132 mW in the order
above. UART TX gives 2.978, 0.0249 and 0.0215 mW. These figures exclude
other macro pins, net switching, clocks outside the macro, the added logic,
leakage and pads. Use representative gate traces and extracted loads to
establish a whole-design power delta before adopting a gate for energy alone.

The 1.20 V library set characterizes both `sg13cmos5l_lgcp_1` and
`sg13cmos5l_slgcp_1` at all three corners. Use a latch-based integrated
gate with an enable that meets its clock-gating checks. A register enable
alone can leave the clock tree switching. Avoid combinational AND gates on
clocks. Start with SRAM enables, operand isolation and infrequently updated
register banks. Verify reset, wake, test bypass where required, scan/load
access and minimum pulse widths. Clock gating preserves state and leakage.

**Supply gating is a separate physical design.** The current VPWR/VGND
network and common SRAM supplies have no switched domain. The installed
standard-cell Liberty views do not identify a complete switch, isolation
and retention cell set. Treat rail shutoff as deferred until there is a
supported switch network, isolation sequence, restore or reload contract
and power-aware verification. Never shut off a wake detector or the
circuit responsible for releasing the pins.

### Cross-channel CRC experiment

Two standalone, bit-serial designs used the same two independent 32-bit
remainder registers and runtime seed and reflected polynomial inputs.
The shared version uses round-robin grants and requires a stalled producer
to retain its bit. Synthesis used Yosys and ABC with the typical IHP
standard-cell Liberty file. These are mapped cell areas before placement,
excluding external configuration storage, input queues and clock trees.

| Design | Cell area | Clocks for two concurrent 72-bit streams |
| --- | ---: | ---: |
| Two local update units | 6,681 µm² | 72 |
| One shared unit with two contexts | 7,154 µm² | 144 |

Both returned CRC-32 0xCBF43926 and CRC-16/USB 0xB4C8 for ASCII
`123456789`. The context multiplexers and arbitration cost more than the
logic saved in this specific implementation. A shared byte-parallel CRC
with much more combinational work per update would be a different trade.
The CRC trial has no integrated PVT or power results.

For a production stream, accept one update on each valid, protected data
bit, once per bit. Exclude inserted stuff bits, idle symbols and unprotected
fields. Latch errors and the final remainder for the rule engine. Simultaneous
full-duplex protected TX and RX require independent contexts and enough
update ports for both directions.

### Post-route timing at 60 MHz

All times are worst setup / worst hold slack in ns. Core utilization includes
the two program macros. Each run uses 16.666 ns, 250 ps uncertainty,
0.95/1.05 timing derates and nominal OpenRCX parasitics. The fast model
uses −40 °C standard cells and the available −55 °C SRAM model at 1.32 V.
Typical is 25 °C at 1.20 V and slow is 125 °C at 1.08 V.

| Variant | Core | Fast | Typical | Slow | Electrical checks |
| --- | ---: | ---: | ---: | ---: | --- |
| Revision 2 | 26.97% | 10.5652 / 0.1332 | 7.6318 / 0.2844 | 2.1386 / 0.5595 | Pass |
| Read suppression | 27.26% | 10.3743 / 0.1185 | 7.0606 / 0.2780 | 1.2521 / 0.5675 | Pass |
| Transfer | 27.71% | 10.2650 / 0.1151 | 6.8226 / 0.3216 | 0.8280 / 0.6218 | Pass |
| Loader clock gate, default CTS | 27.48% | 10.2197 / 0.0767 | 6.8312 / 0.2404 | 0.9158 / 0.5320 | Reject, one fanout violation per corner |
| Loader clock gate, 100 µm CTS spacing | 27.58% | 9.9224 / 0.1084 | 6.3559 / 0.2916 | 0.1558 / 0.6097 | Pass |

The default gated tree drove 16 loads from a clock buffer rated for eight.
The [OpenROAD CTS spacing setting](https://openroad.readthedocs.io/en/latest/main/openroad/cts/README.html)
was changed to 100 µm for the final trial. The root now drives two loads.
Both loader gate enables appear in min and max timing reports in all three
corners. Their worst setup and hold slacks are 5.8587 ns and 0.7237 ns.
The limiting setup path is elsewhere, from the channel 0 SRAM to loop
counter bit 3. The ungated Transfer variant is limited by the channel 0
SRAM to the RX FIFO occupancy register. No timing constraints were relaxed.

**Selection.** Start with Transfer and read suppression. It preserves
0.828 ns of worst setup slack and 0.115 ns of worst hold slack. The
100 µm clock tree meets the target, but its 0.156 ns setup margin gives
little room for future routing changes. Keep that experiment as evidence
that a gated loader is feasible. A single placement does not establish
repeatability or isolate the effects of a clock gate from routing changes.

All three alternative RTL designs passed the 17 existing pin tests.
Transfer and the gated RTL each passed six more RTL tests covering access
counts, simultaneous SPI, UART transmission, event cancellation, width
and phase limits, and stopping during a burst. A separate test counted
loader clock pulses. Functional gate simulation exercised four focused
tests for read suppression and seven each for Transfer and both gated
routes. The four common tests cover loader faults, parallel events, SPI
modes and stateful actions. The three extra tests exercise simultaneous
transfers, UART and preemption. These are zero-delay simulations. Static
timing used post-route parasitics.

The experiments stopped after post-route timing. All had zero detailed
routing errors, antenna violations and disconnected pins. The SRAM stripe
step produces the same preliminary PDN warnings as revision 2. The trials
did not rerun final rail connectivity, LVS or full Tiny Tapeout KLayout
precheck. The previously verified revision remains the production design.

## Order of development

1. **Local timed transfers and read suppression.** Preserve the original
   rule encoding. Reserve an extension discriminator with an explicit
   version check, validate all field combinations and make staying at the
   same PC an invariant of hardware. The study uses an experimental WATCH
   encoding with reserved bit 12 set and a self-addressed miss field. Do
   not load it on revision 2. Reject clock/TX pin overlap and invalid
   descriptors, and specify whether a cancelled burst discards its partial
   receive byte. Prototype tests cover release and cancellation of the
   final action. They do not implement rollback of earlier bits.
2. **Capture and conditional timing.** Let an external edge, a duration or
   a qualified input advance the phase counter. Add sticky edge status,
   adjustable input sample delay, programmable TX release and an optional
   high-time selection by data bit. These enable SPI target transfers,
   I²C clock stretching and nine-clock bytes, I²S word boundaries,
   1-Wire turnaround and pulse-width devices. A timestamp FIFO needs an
   explicit overflow flag. A gapless transmit stream must be prefetched.
3. **Streaming checks and encoding.** Add the small independent parity/CRC
   contexts along the shifters. Then introduce clock recovery, NRZI and
   stuffing for low-speed USB or Manchester for 10BASE-T. A transmitted
   stuff bit consumes time without advancing the payload, counters or CRC.
   Confirm the receive phase, end-of-packet handling and reply deadline
   before adding higher-level transaction policy.
4. **Shared packet storage when workloads require it.** Register arbitration
   at the byte boundary. Give each lane a reserved service slot or a
   documented maximum latency. Use a local reply register for time-critical
   responses. Share one timestamp source with independent local captures
   if correlating transactions across channels is valuable.

At 60 MHz, low-speed USB at 1.5 Mbit/s allows 40 clocks per bit. A
10BASE-T receiver sees six clocks per bit and just three per Manchester
half-bit. Synchronization, phase uncertainty and external I/O delays consume
part of that budget. Neither link has been demonstrated. Both require
appropriate electrical interfaces. See the [USB 2.0 specification](https://www.alsa-project.org/files/pub/manuals/usb/usb_20.pdf#page=45),
[10BASE-T receiver description](https://ww1.microchip.com/downloads/en/DeviceDoc/KSZ9031MNX.pdf#page=19)
and [competition board limits](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/).

Before integration, move the repeated phase decode and FIFO strobes off
the SRAM-to-state path wherever possible. A registered command and a
one-word lookahead are candidates. Account for any added issue cycle
explicitly. Measure the last captured bit to first returned bit in addition
to clocks per byte. Preserve the two-clock input synchronization contract.
Extend testing to phase drift, short pulses, stop/reset on every
phase, simultaneous FIFO activity, abort on the last edge and repeated
back-to-back transactions. Repeat extraction and both minimum and maximum
delay checks after each routing change. Require clean slew, capacitance,
fanout, gating and pulse-width checks plus final power continuity, LVS and
Tiny Tapeout precheck before replacing the production build.
