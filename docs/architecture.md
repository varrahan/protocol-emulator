# Programming the protocol emulator

Each channel can evaluate one 64-bit rule per clock. One program can drive SPI while
the other listens to UART. Both can start on the same edge. Each channel owns two 256 × 32
single-port SRAM banks. The four banks provide 4 KiB total, with
independent address paths between channels.

This design borrows the separation between parsing, match-action control and
output formatting from [programmable switches](https://p4.org/wp-content/uploads/sites/53/2024/10/P4-16-spec-v1.2.5.html).
Here a rule handles one instant in a serial exchange. The shifter collects bits,
a rule can classify the byte and dispatch through a table, and later rules emit
the reply. The instruction set is specific to this chip. There is no P4 compiler,
dedicated packet SRAM, parallel TCAM search or Tofino binary compatibility.

## Execution

```text
             host port  ── select, load, start, stop, byte FIFOs
                                   │
           ┌───────────────────────┴───────────────────────┐
           │                                               │
       channel 0                                       channel 1
     uio[3:0] P3..0                                  uio[7:4] P3..0
        mark ───────────────────────────────────────────► peer
        peer ◄─────────────────────────────────────────── mark
     RX FIFO ───────────── optional route 0 ────────────► TX FIFO
     TX FIFO ◄──────────── optional route 1 ───────────── RX FIFO

     Per channel
     pins → two input stages → history ──┬→ abort mask ──────────┐
                                        │    deadline ──────────┤
     RX, age, count, flags, peer ───────┴→ row predicate ───────┤
                                                 ↑              ↓
                                           current rule    next address
                                             ↑   │              │
                           2 × 256 × 32 SRAM ┘   │              │
                                    ↑────────────┼──────────────┘
                                    parallel actions on hit
                                      ↙          ↓          ↘
                             pin drivers    shifters     byte ALU
                                            2 FIFOs     4 registers
```

START primes address 0 and initializes the execution context. Row 0 takes
effect at the next rising edge. The SRAM reads the successor while the current
row commits, so there is no branch bubble. Each channel needs its own SRAM
for deterministic simultaneous execution. The host can load a stopped channel
while the other runs. Reset, deselection, stop, halt and fault release the pins
and clear the marker. Reset and clear invalidate program length and both
FIFOs. Stop preserves the image and queued data. Stop and start reset PC,
age, count, shifters, byte registers, equality flag, marker, event state,
pin drives and completion flags. Each TX and RX FIFO holds eight bytes.

Host bus and pin inputs pass through two flip-flops. While running,
the channels also keep the previous synchronized pin sample. A new
external level stable before edge N can affect an output
at edge N+2 if the matching rule is active. Allow for phase uncertainty and any
extra rules in a polling loop. Edges are not queued. Pulses shorter than the
sampling interval can be missed. A peer sees a change of marker on the next
clock. Pin groups are fixed. The channels can exchange events via markers
and bytes via the optional FIFO routes. Pin-level loopback uses external wiring.

### Shared and interface clock gates

The [top level](../src/project.v) continuously clocks both synchronizer
stages for all host and pin inputs. The integrated `core_gate` opens on
reset (including deselection), a pending synchronized request or work on
either lane. It supplies both channels, the four SRAM clock gates, the
interface gate and the wait register. All state stays powered. Pin changes
alone cannot reopen the gate when both channels are stopped.

Revision 6 can pause the common clock after a stable miss that loops back
to the same pin or TX-valid rule. Both lanes must be stopped or eligible,
both packet engines asleep and neither FIFO link transferring. An armed
measurement, countdown, pin abort, match or changing wake input prevents
sleep. The last active edge registers the decision. Polling a TX predicate
is safe because only the host and the other lane can provide new data.

For each running lane, either sample of a pin predicate or WATCH guard
automatically enables wake on that pin. The programmable mask adds pins.
A change relative to saved history on any enabled input opens the clock
for the next ordinary evaluation. This includes a one-cycle pulse. Once
awake, the interface refreshes all history bits before the next row.
Ignored pins can have stale history only while the current row and guard
do not inspect them. A wake itself does not advance the PC.

The child `interface_gate` clocks eight pin history bits, seven host response
and selection bits, eight extra wake bits and two route bits. Given an
active core clock, it opens on reset, a synchronized request or a difference
between `pin_sync` and `pin_prev`. FIFO transfers
continue on the channel clocks without requiring a host transaction.

A request gets the ordinary ACK edge, including when the command is
rejected. A pin debug read uses the live synchronized sample. An accepted
START clocks the synchronized inputs into pin history and primes SRAM.
Row zero sees the next pair of samples one clock later. This preserves
first-edge detection for single and simultaneous starts. Sleeping lanes
still report running and retain their output levels and enables.

### Execution clock gating

Each channel has separate integrated gates for execution and timing.
Both use the shared gated clock. Their enables respond to the synchronized
inputs and the current row before the active edge. A wake-up consumes
no additional instruction or clock cycle. Each lane also has a packet clock.

| Condition | Execution registers | Timing counters |
| --- | --- | --- |
| Stopped after initialization, no FIFO command | Hold | Hold |
| Host TX nibble or RX pop | Clock FIFO control, even when stopped | No extra pulse |
| Ordinary predicate miss pointing back to this row | Hold | Hold |
| Waiting for `after` | Hold until match | Count until match |
| Ordinary match or miss to another row | Commit, even for a matched self-loop | Clear age when leaving a timed row |
| Transfer | Clock on issue, pin or shift actions, samples and completion | Advance the sequencer |
| Interrupt | Release outputs and enter the handler | Cancel any active timer or transfer |
| Reset, deselection, clear, stop or accepted start | Initialize | Initialize |

The execution clock also serves the FIFO heads,
pointers, counts and TX staging register. A program pull or push enables
it as part of its ordinary action. Host commands 3, 4 and 6 request a
pulse directly. A routed byte wakes both execution clocks even when a
program is waiting. Reading status or peeking at a byte does not request one.
The loader clock serves the nibble count, last loaded address, loaded
flag and staging word.

### SRAM bank clocks

Each [channel](../src/protocol_channel.v) addresses 256 rows. The
loader writes all 64 bits of a row on one edge. START, a new instruction
and a watchdog redirect also open both gates. On a predicate self-loop
the two output registers retain the instruction with both clocks stopped.

During a packet, address bits 10 through 3 select the row and bit 2
selects the bank. Bytes 0 through 3 use the low half, bytes 4 through
7 use the high half. The low two bits select a byte within the bank.
The engine saves the selector with each read request, so the returning
byte can cross a bank or row boundary without an extra cycle. Only the
selected bank receives a clock pulse. Each macro has MEN tied high.
Its integrated gate supplies the access strobe and WEN selects writes.

The inactive half can hold data from an unrelated row. During packet
execution the channel decodes a synthetic instruction made from the saved
resume address. Before resuming normal decode it reads both halves again.

### Packet clocks

Each packet engine uses four write banks under the lane's packet gate.
The enables use current state and synchronized inputs. The bit counts
below are per lane after synthesis.

| Bank | Bits | When the gate opens |
| --- | ---: | --- |
| Setup | 104 | Descriptor issue and CONFIG or POLY decode |
| Bytes | 73 | Decode, SRAM access or read response, receive-byte advance |
| Report | 59 | Issue, decode, check, GET, validation, collision, PID completion, turnaround or USB SE0 timing |
| Symbol | 76 | Decode, check, transmit tick, receive sample or gap tick |
| Parent | 25 | Every active packet cycle, including line timing, edge detection and SNI launch |

Two parent registers per lane launch SNI TX data and enable on the falling
edge. This leaves half a cycle for the synchronized TX tick and bit selection
to settle. The shifter and CRC still advance on the following rising edge.
The clock checks trace the four inverted clock paths to their packet gates.

The [clock plan](../scripts/clock_trim.py) connects each launch inverter
to its own gated packet clock ahead of register balancing buffers. This
gives the outputs more time and shortens the input paths' timing budget.
Each [channel](../src/protocol_channel.v) instantiates a single IHP mux
for the TX_EN output enable. That keeps the select from splitting into
paths that could momentarily drive the pin during a change of ownership.

The prior [8 × 4 build](sni-hold.md) used a placement-specific rewrite
to obtain that mux and tune individual drivers. The combined 6 × 4 flow
selects drivers from new timing reports, then re-extracts for hold repair.
See the [physical design notes](physical.md) for the verification scope.

The report bank includes `cooldown` and `zero_time`. A nonzero cooldown
opens its gate even on cancellation, so an abort can clear it. The
symbol bank includes `gaps`. Manchester half-bit changes stay on the
parent clock. Reset opens all four banks. The independent byte-count
clock still runs on reset, decode and byte advances.

### CRC configuration clocks

Each [packet engine](../src/packet_engine.v) has four 32-bit configuration
words. Each word has its own integrated gate driven by the lane's packet
clock. An uncancelled decode of `POLY`, `SEED`, `XOROUT` or `RESIDUE`
clocks just that word from argument bits 44 through 13. The setup bank stores the
width. The packet state machine checks its range. During transmission and reception,
the running CRC changes while the configuration clocks remain idle.

Reset, clear, accepted start and stop clock all four words to zero.
A watchdog cancellation during decode suppresses the write. No additional
instruction, data copy or cycle is required.

### FIFO storage clocks

Each FIFO has a front register and an eight-byte ring. A push into an
empty queue, or a simultaneous pop and push with one byte present, replaces
the front register directly. This bypass leaves the ring clocks idle.
Clearing the queue resets its control state without writing the ring.

By default, [queue8](../src/protocol_channel.v) uses one latched IHP
clock gate per FIFO. The gate opens for a push that writes the ring.
All 64 backing bits receive the clock edge, and the three-bit write
address selects the byte that changes. The front, pointers and count
remain on the channel execution clock. See the [routed results](sram-banks.md).

The optional `FIFO_BANKS` definition selects two or four banks for TX
and RX on both channels. High address bits select the gate, and the
remaining bits select one byte in the bank. All configurations preserve
the same capacity, host interface and read latency.

An external-clock transfer still monitors synchronized edges. A waiting
rule can be interrupted even when the execution and timing clocks are idle.

### Watchdog and capture clocks

Each channel has a dedicated integrated clock gate for the 16-bit
`remaining` register. The watchdog clock opens for initialization, loading
a nonzero deadline and every clock while the count is nonzero. An active
count also supplies the edge needed to reload, disarm or cancel it. A
pin-only WATCH with the counter already at zero needs no countdown clock.

The context bank holds the WATCH descriptor and cause, ALU registers,
capture state and transfer limits. It clocks on initialization, a relevant
matched action, an armed capture or cancellation. A pending deadline
alone leaves it idle. The pin and expiry comparisons are combinational.
An interrupt wakes the context and execution banks on the triggering
edge. If the two events coincide the pin handler wins.

Rearming replaces the old count. A zero-timeout WATCH disables the
deadline. STOP, CLEAR, reset, halt, fault and preemption cancel a running
count. A completed pulse remains readable after a watchdog interrupt.
An unfinished capture is cancelled. The host commands and program
encoding are unchanged.

## Host port

Hold `ui_in=0` while asserting synchronous active-low reset. Use `ena=1` and
hold reset through a low clock phase and the following rising edge so
the gates can latch reset. Write command and data with the current request bit, let
the bus settle for at least one full chip clock, then invert request. Keep the
payload stable through acknowledgement. Wait for the reply to settle before
sampling it. The [driver](../tools/host.py) uses a 1 µs guard time at 60 MHz.

| Port | Bits | Meaning |
| --- | --- | --- |
| ui_in | 7, 6..4, 3..0 | Request toggle, command, data nibble |
| uo_out | 7, 6, 5..4, 3..0 | Acknowledge toggle, rejected command, live running bits for 1 and 0, reply |
| uio | 3..0, 7..4 | Local P3..P0 for channel 0 and channel 1 respectively |

A rejected command is acknowledged and has no host side effects. Commands
return the pre-command status snapshot unless an alternate reply is listed.
Status bits from 3 to 0 are fault, clean halt, host TX ready and host RX valid.
Reset also selects channel 0 and clears the handshake.

| Command | Data | Operation |
| --- | --- | --- |
| 0 | 0 or 1 | Select channel in bit 0 and return its status |
| 0 | 2 | Read the selected channel's extra wake mask in bits 3..0 |
| 0 | 4..7 | Set extra wake bits P1:P0 from data bits 1..0 while stopped |
| 0 | 8..11 | Set extra wake bits P3:P2 from data bits 1..0 while stopped |
| 1 | 0 | Stop and clear selected channel, including prior image and FIFOs |
| 1 | 1 | Start selected channel from row 0 |
| 1 | 2 | Stop selected channel |
| 1 | 3 | Start both together, rejected unless both are ready |
| 1 | 4 | Capture status bits 3..0 are overflow, valid, measuring and armed |
| 1 | 5..8 | Captured width, least-significant nibble first |
| 1 | 9 | Latest packet receive status or transmit collision |
| 1 | 10..11 | Committed packet length bits 3..0 and 7..4 |
| 1 | 12 | Packet engine busy in bit 3 and length bits 10..8 |
| 1 | 13 | Enable selected RX to peer TX, return the previous route mask |
| 1 | 14 | Disable selected RX to peer TX, return the previous route mask |
| 1 | 15 | Read both route bits, even while running |
| 2 | 0..15 | Append a program nibble, most significant first. Every 16th nibble writes one row |
| 3 | 0..15 | Stage the low nibble of a TX byte |
| 4 | 0..15 | Commit the TX byte with this high nibble |
| 5 | ignored | Peek low nibble of RX byte |
| 6 | ignored | Read high nibble and consume RX byte |
| 7 | index | Read a debug nibble |

A channel is ready if stopped with 1..256 complete rows and no partial row.
The loader rejects writes during execution or past capacity. TX writes require
room and command 4 requires a staged low nibble. Read low before high. A read
from an empty RX FIFO is rejected. A simultaneous host pop and program push
returns the old head and appends the new byte, including at full occupancy.
A push when full without a pop or a pull when empty faults the channel.
TX host writes use pre-command capacity. A full TX rejects a write even
when the program pulls that clock. Staging a low nibble reserves no slot.

Debug indices are 0 status, 1/2 PC low/high, 3 sampled pins, 4 enable mask,
5 output values, 6/7 counter low/high, 8 partial nibble count, 9/10 last
complete address low/high and 11 flags (ready, loaded, mark, peer from bit 3
to 0). Revision 2 adds the following indices. Separate reads of a running
channel can see different instants.

| Index | Reply |
| --- | --- |
| 12, 13 | TX and RX occupancy respectively, each 0..8 |
| 14 | Bit 3 equality, bit 2 guard armed, bits 1..0 last guard cause (0 none, 1 pin abort, 2 timeout) |
| 15 | Engine revision, currently 6 |

Program the optional mask **after loading and before starting**. For example,
`host.set_wake_mask(1, 0b1000)` adds local P3 (chip P7) on lane 1.
`host.wake_mask(1)` returns the programmed bits alone. The two writes are
independent. A write while that lane runs returns ERROR and leaves its mask
unchanged. STOP preserves the mask, CLEAR zeros the selected mask, and
reset or deselection zeros both. Zero gives automatic wake only. Set all
four bits to wake on every local transition. Neither setting can suppress
a necessary wake. Existing images and documented selects 0/1 are unchanged.

Use `revision()`, `queue_levels(channel)` and `event_status(channel)`
on the host. Existing images assembled for revision 1 retain their ordinary
operation encodings. Software that used TX backpressure to detect consumption
of a single byte should now poll the TX count. Allow room for all unread RX
bytes and use the space predicate when the external protocol permits waiting.

## Revision 5 FIFO routing

Bit 0 connects RX0 to TX1. Bit 1 connects RX1 to TX0. Bits 3 and 2
read zero. The directions can run concurrently. The existing byte queues,
instruction encoding and marker signals retain their roles.

1. Load both channels. Reset, deselection and CLEAR on either channel
   disable both routes. CLEAR flushes only the selected channel's queues.
2. With both channels stopped, call `set_fifo_route(source)` for each
   direction. Use `set_fifo_route(source, False)` to disconnect and
   `fifo_routes()` to read the mask. A route change while either channel
   runs is rejected. Enabling also rejects a staged low TX nibble at the
   destination. Complete the host byte or clear that channel first.
3. Start both. On each clock with both running, a nonempty source and
   room at the destination, the old RX head moves to the TX tail. The pop
   and push are atomic. Committed bytes already in either queue stay in
   order. A full TX stalls that direction until the clock after a pull.
   RX can refill on a simultaneous pop, including at full occupancy.

While configured, a route owns its source RX and destination TX even when
paused. Commands 5 and 6 on that RX and 3 and 4 on that TX are rejected.
The corresponding host status bits read zero. Debug queue levels report
physical occupancy. Unrouted endpoints remain available to the host.
Program predicates and packet operations always see the real queues.

STOP on either side suppresses movement on its command edge and preserves
queued bytes and configuration. HALT or a fault can coincide with one
last transfer of a previously queued byte. Movement pauses on subsequent
clocks until both channels run again. To recover queued bytes at the
host, stop both channels and disable the route before reading RX.

Backpressure pauses the link. An external transmitter can keep sending.
A push into a full RX without a concurrent pop still faults. Use `space`
or a packet drain when waiting is possible. Programs that both wait for
the peer to consume data can stall. Use WATCH deadlines or host STOP for
recovery. Neither direction depends combinationally on the peer's actions.

## Rule format

Each row occupies eight bytes, big-endian. See the [assembler](assembly.md).
A match commits the actions and normally branches to hit. A miss changes
only control flow and age. The assembler defaults hit to the next row and
miss to the current row. All addresses must be inside the loaded image.

| Bits | Field | Encoding |
| --- | --- | --- |
| 63..56 | hit | Absolute address, or dispatch base |
| 55..48 | miss | Absolute address |
| 47 | invert | Negate predicate |
| 46..44 | predicate | Index below |
| 43..28 | argument | 16-bit threshold or 8-bit mask followed by 8-bit value |
| 27..20 | static pin actions | Two bits per pin starting with P0 in 21..20. 0 hold, 1 low, 2 high, 3 release |
| 19..18, 17..16 | TX pin and mode | 0 none, 1 MSB first, 2 LSB first, 3 MSB first open-drain |
| 15..14, 13..12 | RX pin and mode | 0 none, 1 shift left and insert at bit 0, 2 shift right and insert at bit 7, 3 clear |
| 11..8 | auxiliary operation | Index below |
| 7..0 | immediate | Literal, loop count, marker bit, dispatch mask or register number |

| Predicate | Match condition |
| --- | --- |
| 0 always | True |
| 1 pins | Masked comparison of previous pins in the high nibble and current pins in the low nibble |
| 2 after | Age is at least the encoded threshold |
| 3 tx | TX FIFO contains data |
| 4 space | RX FIFO has room for a byte |
| 5 byte | Masked comparison of RX before any shift in this row |
| 6 count | Loop counter nonzero |
| 7 peer / equal / captured | Arguments 0, 1 and 2 test the peer marker, comparison result and valid pulse width respectively |

Masked equality is `((input ^ value) & mask) == 0`. The assembler accepts
`!` before a predicate to invert it. Pin strings run P3 to P0. A dash ignores
an input or leaves an output unchanged. Use `z` to release an output.
`when=pins:---1:---0` detects a P0 rising edge.

Age starts at zero, increments on a timed self-looping miss, saturates at 65535
and resets on a hit or a change of row. The assembler encodes `after(N)` as
N−1 for a delay of 1..65536 clocks, including the matching clock. At 60 MHz
a 6-clock delay gives 100 ns. Use a counter or repeated waits for longer delays.

| Auxiliary operation | Action on match |
| --- | --- |
| 0 nop | No additional operation |
| 1 pull | Take the oldest TX FIFO byte into TX |
| 2 push | Append RX to the RX FIFO and clear RX |
| 3 load | Set TX to the immediate |
| 4 copy | Set TX to RX |
| 5 set_count | Load the loop counter with the immediate |
| 6 dec | Decrement modulo 256 |
| 7 dispatch | Jump to `hit OR (RX AND immediate)` |
| 8 halt | Stop cleanly and release outputs |
| 9 mark | Set the persistent peer-visible bit to immediate bit 0 |
| 10 save | R[i] ← RX |
| 11 restore | TX ← R[i] |
| 12 xor | R[i] ← R[i] XOR RX |
| 13 add | R[i] ← (R[i] + RX) modulo 256 |
| 14 cmp | Record whether R[i] equals RX, preserving both operands |
| 15 WATCH and extensions | Bit 12 selects the descriptor format described below |

TX uses the previous register value, shifts in zero and overrides a static
action on the same pin. Open-drain sends zero by driving low and one by
releasing the pin. Pull, load, copy and restore override the shifted TX register.
Push, copy and byte ALU operations include a same-row input sample. Dispatch uses the pre-shift
RX byte. The assembler rejects conflicting pin actions and overlapping base
and dispatch mask bits. Halt ignores other actions. An out-of-image successor,
empty pull or full push without a concurrent pop
stops with fault before the row can apply its outputs.

Each channel has four private byte registers. Select one with `R0` through
`R3`. For example, `add R2` updates R2 and `restore R2` prepares it for
transmission. A matched
`cmp` updates the persistent equality flag on the clock edge. Branch on
`when=equal` or `when=!equal` from the next row onward. Arithmetic leaves that
flag unchanged.

## Parallel event matching

`watch` programs two independent guards. The pin guard compares the
same eight synchronized current and previous input bits as the pins predicate.
The independent deadline counts down across hits, misses and branches.
Once armed, both run alongside the normal row every clock.

| WATCH bits | Encoding |
| --- | --- |
| 63..56 | Next row after arming |
| 55..48 | Pin abort handler address |
| 47..32 | Deadline in clocks, 1..65535, or 0 to disable |
| 31..24, 23..16 | Pin mask and value. Zero mask disables the pin guard |
| 15..12 | Zero for WATCH |
| 11..8 | 15 |
| 7..0 | Timeout handler address |

The first check is on the clock following WATCH. A deadline of N fires on
the Nth monitored clock. A pin abort wins a tie with timeout. Both override
the current row, including a halt or another WATCH. Host reset, clear and
stop always take precedence. An event cancels the interrupted row, releases
all local pins, clears the marker and row age, and fetches the winning
handler. That handler executes on the next clock. An invalid destination
faults before any action. Independent host transactions still complete.

Both guards disarm together on an event, halt or fault. The cause persists
until another WATCH, stop, start, clear or reset. An event preserves the
shifters, counter, equality flag, registers and FIFO contents. Use an empty
`watch` to disarm explicitly before starting the next phase. New
conditions are checked from the next clock, with no queue of pending edges.

```asm
watch abort=1--- on_abort=cancel timeout=600 on_timeout=late
nop when=pins:---1:---0 sample=msb:P1
watch
push
cancel: halt
late: mark 1 hit=late
```

This waits for a rising P0 to sample P1. P3 high aborts. At 60 MHz the
deadline is 10 µs. The guard still applies on the disarming row, so the
entire protected sequence must finish before expiry.

## Example of a timed rule sequence

```asm
nop when=pins:---1:---0 pins=--1-
nop when=after:6 pins=--0- hit=0
```

This emits a six-cycle pulse on P1 when P0 rises. The first two rows occupy
16 bytes. While waiting for the pulse to finish, the channel ignores new edges.
For conditional responses see the
[SPI responder](../examples/spi_responder.pe). It tests the upper six
opcode bits, uses the lower two to index four actions and serializes the
chosen reply without host intervention.

## Revision 4 packets

[Packet instructions](packets.md) use extended kind 7. The packet engine
parks the program counter and takes ownership of the SRAM port. A packet
operation releases the old pin configuration. Reinitialize pins explicitly
when switching back to ordinary rules. The other channel remains independent.

## Revision 3 transfer descriptors

A running channel normally executes one ordinary row per clock. On a
self-looping miss, the SRAM holds its last output. A transfer occupies its
row from issue until completion. The local phase counter or synchronized
input advances the shifters without program fetches on intermediate clocks.
One channel can transfer while the other executes unrelated rules.

The auxiliary code is 15. Bit 12 distinguishes the original WATCH (0)
from the extensions (1). With bit 12 set the nominal miss byte belongs
to the descriptor. Hardware parks the PC without following a miss address.
Bits 63..56 always identify the next row. An out-of-bounds target faults
at issue. Programs from the current assembler using these operations
require at least revision 3. The host checks the revision before clearing the
channel for such an image.

| Bits | Transfer field |
| --- | --- |
| 55, 54..53 | In timer mode, enable automatic active-low select and choose its pin |
| 53 | In edge and stretch modes, release TX at completion |
| 52 | In edge mode, finish on the last leading sample |
| 51..48 | Timer mode receive offset, 0..15 clocks |
| 47..36, 35..24 | Phase A and B durations minus one, each 1..4096 clocks |
| 23..21 | Number of bits minus one, 1..8 bits |
| 20..19, 18..17, 16..15 | Local clock, TX and RX pin indices |
| 14, 13 | Clock idle level and sample phase, the two SPI mode bits |
| 12, 11..8 | 1, 15 |
| 7, 6, 5, 4 | LSB first, drive clock, enable TX, enable RX |
| 3..1, 0 | Operation and open-drain TX flag |

Use zero for unused fields. Keep driven pins distinct. External clocks are
data at the input synchronizer. They never clock internal logic directly.
Before sampling an input pin, ensure earlier rows have released it.

### Clock, edge and level operations

- **0, timer.** The issue edge drives the idle clock level if enabled,
  asserts optional select and launches the first TX bit for CPHA=0.
  Phase A ends with the leading edge. Phase B ends with the trailing
  edge. Without a clock pin the same phases run internally. CPHA=0 samples
  on leading edges and updates TX on trailing edges, skipping the last
  update. CPHA=1 transmits on leading edges and samples on trailing edges.
  An optional CPHA=0 sample offset moves capture into phase B without moving
  the output edges. It must be less than B. A timed row takes
  `1 + bits × (A + B)` clocks including issue. Select stays asserted until
  an ordinary action releases it. Another descriptor consumes a new issue
  clock, so allow an extra clock between words.
- **1, edge.** Release the clock pin at issue and wait for the first
  synchronized transition away from the configured idle level. Each
  subsequent transition advances one phase. The first edge must be
  observable after issue. No events are queued. CPHA=0 can finish on the
  last receive sample for command decoding before the next falling edge.
  The clock and TX pins must differ.
- **2, stretch.** Drive SCL low for phase A, release it, and count phase B
  only while synchronized SCL is high. A low observation restarts the high
  count. At the end of B sample optional RX and pull SCL low. The first
  open-drain bit launches on issue. Later TX bits launch one clock into
  phase A, so choose A ≥ 2 for transmit. Use mode 1. The I²C program
  releases SDA explicitly before the one-bit ACK descriptor. It assumes
  one controller. It does not implement arbitration.
- **4, pulses.** On issue drive the selected clock pin high. Bits 35..24
  set the whole bit period minus one. Bits 47..36 and 55..48 set the high
  time minus one for a zero and one respectively. A one can be high for
  up to 256 clocks. Both widths must be strictly less than the period.
  Consume one TX bit at each period boundary. End low.
- **6, wait level.** Use bits 20..19 for the input, bit 14 for the level,
  and bits 47..36 for the consecutive sample count minus one. The first
  sample follows issue. A mismatch clears the count.

All modes support WATCH. Its timeout includes the issue clock if already
armed. An event wins even on the last edge, suppresses that edge and
releases the pins. Earlier samples and shifts remain in the registers.
Reinitialize them as needed in the handler. A host stop, reset or clear
cancels the operation. A program using an external clock or a qualified
level can wait indefinitely without a deadline.

```asm
nop pins=1z00
ready: pull when=tx
transfer first=6 second=6 clock=P0 tx=P1 rx=P2 select=P3
push when=after:6 pins=1--- hit=ready
```

### Pulse capture

Operation 3 arms a one-shot width measurement. Bits 20..19 select the pin,
14 selects the active level and 47..32 specify the minimum accepted width
in clocks (1..65535). The first synchronized transition to that level after
arming starts the count. Returning to the opposite level finishes the
measurement. Shorter pulses are discarded and the detector stays armed.
A duration longer than 65535 clocks saturates at 65535 and sets overflow.
Validity is sticky and can be tested with `captured` or `!captured`.
The counter runs independently while the program executes normal rules.

Operation 5 copies either the low (bit 0 clear) or high (bit 0 set) byte
of a valid width to RX for classification or a subsequent PUSH. Reading
before completion faults. The four status bits and 16-bit width are also
available through command 1. The driver returns `(clocks, overflow)` from
`pulse_width(channel)`, or `None` before completion. Read the result before
rearming. The four host nibbles are separate transactions.

A new arm, reset, clear, stop or start clears the result. Pin abort,
timeout, halt and fault cancel an in-progress capture and preserve any
already valid result. The interrupting clock does not count a new sample.
There is no queue for later pulses.

```asm
wait_level pin=P0 level=0 clocks=3
capture pin=P0 minimum=3
wait captured
read_capture
push
read_capture high_byte=1
push
halt
```
