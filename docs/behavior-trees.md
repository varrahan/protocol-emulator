# BT-PISA behavior trees

For a complete autonomous register read, start with the [sensor example](../examples/sensor.pe)
and its [recovery tests](peripherals.md). It uses a repeated START, validates the ID,
retries once and routes exactly one result to a second channel.

Use a tree when a channel should complete one transaction, choose a recovery
path locally and return a result to the host. The [compiler](../crates/compiler/src/parser/tree.rs)
maps the tree onto the existing [64-bit match-action rows](architecture.md#rule-format).
The channel PC remembers the current leaf. No extra status bits, stack,
instruction format or hardware revision are needed for tree control.

## Design origin

Jiaorui Huang, Chungang Yang, Tao Feng, Lujia Dong, Alagan Anpalagan,
Qiang Ni and Mohsen Guizani describe behavior trees for network routing in
[Enabling Scalability and Flexibility into Network Routing Protocol using Behavior Tree](https://doi.org/10.1109/MNET.2025.3577627),
*IEEE Network* 40(1), 286–293 (2026). This project adapts the idea to
wire-level protocols. The compiler resolves sequence and fallback branches
at compile time. A held instruction represents RUNNING and the hardware
WATCH bounds the transaction. Revision 5 retains the revision 4 row format,
so the same tree images run on both revisions. The FIFO routes are a
separate host setting.

## Build and test an I²C write

From the project root in WSL, run

```sh
make toolchain
target/release/pec compile examples/i2c_tree.pe --report -o writer.bin
target/release/pec compile examples/i2c_tree.pe -o writer.asm
make test COCOTB_TEST_FILTER=simulator_i2c_tree
```

The [example](../examples/i2c_tree.pe) uses **30 rows (240 bytes)** and four
scratch bytes at addresses 2044–2047, leaving 1,804 bytes free on the lane.
It needs revision 4 for byte SRAM access on the timeout path. The standard
[host driver](../tools/host.py) checks this at load time.

At 60 MHz, connect the selected lane's P0 to SCL and P1 to SDA with pull-ups.
Use a single controller and a target at 7-bit address `0x50`. Load the image,
queue one data byte and start the lane. With an initialized `chip`, a host can
run a single transaction as follows.

```python
from host import DONE, FAULT

with open("writer.bin", "rb") as f:
    chip.load(0, f.read())
if not chip.send(0, 0xB6):
    raise RuntimeError("TX FIFO full")
chip.start(0)
for _ in range(100):
    flags = chip.status(0)
    if flags & FAULT:
        raise RuntimeError("Channel fault")
    if flags & DONE:
        result = chip.receive(0)
        break
else:
    raise RuntimeError("Channel did not halt")
```

| RX byte | Wire behavior |
| --- | --- |
| 0 | Address and data ACKed, STOP completed |
| 1 | Address or data NACKed, STOP completed. An address NACK skips the data clocks |
| 2 | A deadline expired. WATCH released both lines. A target holding SCL low prevents a guaranteed STOP |

The tree first waits for room in RX and a byte in TX. These host waits have
no deadline. Two separate 32 µs deadlines cover bus acquisition through
address ACK, then the data and STOP phase including the bus-free wait.
Each deadline covers the whole phase, including all clock stretches.
The transfer descriptor holds its row until it observes the required SCL
high time. The nominal spacing within a byte is 150 clocks (400 kHz).
The controller releases SDA before the ninth clock. The transfer samples
SDA into RX bit 0. A condition branches on that saved bit after SCL falls.

Each start consumes one TX byte even on address NACK or timeout. The
counter is 0 on success and 1 for a failed attempt. A handled failure still
ends in a clean halt. The host gets the RX result and the normal DONE flag.
There is no dedicated interrupt pin or automatic retry. Check that the bus
is idle before restarting after a timeout. The example omits arbitration
and reads.

## Route the result on revision 5

Load [the SPI transmitter](../examples/bridge_spi_tx.asm) on channel 1 and
the I²C tree on channel 0. Queue one TX byte on channel 0, enable
`chip.set_fifo_route(0)` after both loads and call `chip.start_both()`.
The SPI transmitter sends the result byte MSB first at 5 MHz. The host
cannot read RX0 while the route owns it. The [bridge test](../test/route_checks.py)
holds SCL low, then checks that SPI sends `0x02` and all four queues empty.
Stop channel 1 before reconfiguring the link.

## Write a tree

Place optional named subtrees and one `tree` after the clock declaration.
Use local pins P0 through P3 and [assembly operands](assembly.md#ordinary-rules)
inside the quotes. This example waits for a rising P0, then samples P1 on
the **same** clock as the edge. The fallback records a timeout in the counter.

```text
protocol Sample {
    clock 60MHz;
    subtree capture_edge action "nop when=pins:---1:---0 sample=msb:P1";
    tree sequence {
        wait "space";
        fallback {
            sequence {
                timeout 10us tick capture_edge;
                action "push";
            }
            action "set_count 1";
        }
    }
}
```

| Node | Execution |
| --- | --- |
| `sequence { … }` | On success, continue with the next child. On failure, skip the remaining children |
| `fallback { … }` | On failure, try the next child. On success, skip the remaining children |
| `retry N NODE` | Try the child at most N times, including the first attempt. Stop at the first success. N is 1–255. |
| `condition "byte:1:0";` | Test once. The row's hit and miss fields encode SUCCESS and FAILURE |
| `wait "pins:---1";` | Stay on this row while the predicate is false (RUNNING). Continue on a match |
| `action "pull when=tx";` | Wait for the predicate, then commit all actions once. A transfer holds its own row until complete |
| `timeout 10us NODE` | Arm WATCH around one node, including a sequence or fallback. Expiry takes the failure path |
| `tick NAME;` | Inline a previously declared subtree with the current success and failure targets |

The last child's result propagates to its parent. Branching to a sibling
takes effect on the next clock. Sequence and fallback consume no rows.
Waiting preserves progress through earlier children. A separate condition
followed by an action takes two clocks, so put a timing-critical sample or
drive in the action's own `when=` row. Use `wait "after:6";` for a delay.
Tree schedules preserve leaf boundaries with either optimizer setting.

A root result leads to a clean HALT at `bt_success` or, when needed,
`bt_failure`. Read the final PC using debug indices 1 and 2, or publish a
result with `push`. A hardware fault such as an empty unguarded pull stops
execution immediately and sets FAULT. Fallback only handles tree failures.

## Timing and limits

Retries expand to a fallback of N copies with direct branches. The current
leaf keeps its state while waiting. A retry starts the child at its first
row and retains earlier side effects. Put a timeout inside a retry for a
fresh deadline per attempt, or outside to share one deadline. Use one
watchdog at a time. A hardware FAULT is terminal. Retrying an unbounded
wait cannot make it fail. Check `--report` for the expanded program size.

- WATCH starts counting on the clock after it is armed. For a timeout of
  N clocks, expiry preempts the Nth monitored clock, including a possible
  disarm row. A successful body must finish by clock N−2 so the following
  disarm can complete. Ordinary failure also disarms before returning.
  Expiry cancels the current row and releases the pins. Earlier effects
  such as FIFO consumption persist. Keep one-time result publication
  outside the timeout when recovery also publishes a result.
- A lane has one watchdog. Timeouts accept 1–65,535 clocks and cannot
  nest. Named subtrees expand at every use. The compiler limits trees to
  64 levels and checks the expanded code against the 256-row SRAM,
  including watchdog and terminal rows.
- An action accepts one ordinary data operation, a transfer, pulse or
  capture descriptor, `wait_level`, `store_packet` or `read_packet`.
  Explicit branch targets, dispatch, WATCH and HALT are unavailable inside
  actions. Both packet operations release the pins. The report reserves
  scratch from the lowest referenced
  byte through the end of SRAM. The assembler checks for code overlap.
- The [RTL test](../test/simulator_checks.py) loads the image through the
  host port, queues eight bytes and compares the channel and Python
  simulator every clock. It independently checks the open-drain waveform,
  ACKs, NACKs, stretch duration, stuck SCL at four positions, FIFO counts
  and the result of the next write after recovery.
