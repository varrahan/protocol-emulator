# Optimizing a channel program

Run the [compiler](../crates/compiler/src/lib.rs) with `--report` to print the register
map, buffer addresses, program size and clock bounds on standard error.
Standard output remains valid [assembly](assembly.md). The compiler runs
the [optimizer](../crates/compiler/src/optimizer.rs) by default. Compare schedules with
`--no-opt`, which disables fusion and assigns one register per declaration.
Both modes validate SRAM layout and timing.

```sh
make toolchain
target/release/pec compile examples/buffer_check.pe --report -o packed.asm
target/release/pec compile examples/buffer_check.pe --report --no-opt -o original.asm
target/release/pec compile examples/spi_responder.pe --report -o responder.bin
```

The [buffer check](../examples/buffer_check.pe) copies a byte between SRAM
banks, reads it back and raises two outputs. The two channels in the RTL
test run the schedules together. The success path takes 41 clocks in both.

| Resource | Original | Optimized |
| --- | ---: | ---: |
| Instructions | 16 | 14 |
| Byte registers | 2 | 1 |
| Code bytes | 128 | 112 |
| Buffer bytes | 8 | 8 |
| Free SRAM bytes | 1,912 | 1,928 |

## Instruction fusion

An ordinary row can test a predicate, drive pins, update a byte register and
branch on one clock. Two rules pack into a single row only when the actions
can still commit at the required times.

- A delay of N followed by an unconditional pin write, byte operation or
  TX preparation can use the timed predicate `after:N+1`. For example, at
  60 MHz, `delay 100ns; MARK = LOW;` drives MARK low on the seventh clock.
  The timed row includes the pin write's own clock. If the combined wait
  exceeds 65,536 clocks, the operations stay separate.
- A private register update followed by an unconditional pin write can share
  the pin write's clock. The compiler leaves these separate under WATCH
  because an interruption could expose a different register value.

The scheduler preserves labels, descriptor issue clocks and distinct GPIO
transitions. A smaller program can free space without shortening its waveform.

## Register lifetimes

The compiler follows both sides of branches, dispatch table entries, repeat
backedges and the return to the next iteration. A guard can preempt a
register write before it commits. That path keeps the original value alive
if a later iteration can read it. Two variables may use the same register
when their values never need to coexist and neither write destroys a live
value. Unused declarations take no register.

If allocation fails, shorten the lifetimes or use explicit SRAM buffers
where releasing the pins is appropriate. The compiler never inserts implicit
packet accesses to make room for a fifth live byte.

## SRAM layout

Declare `buffer scratch[8];` inside the protocol before `loop`. Buffers are
packed down from byte 2048 in declaration order. The first eight-byte
buffer occupies addresses 2040 through 2047. Instructions grow up from byte
zero. Each instruction and each dispatch alignment row consumes eight bytes.
The compiler checks for overlap after fusion and alignment, including
reserved buffers with no accesses. The binary contains only instruction rows.

- A store such as `scratch[7] = value;` accepts a byte literal, a variable
  or the current RX name. One row prepares TX, then a one-byte
  `store_packet` takes five clocks.
- A read such as `let result = scratch[7];` uses `read_packet` and takes
  seven clocks. The new name refers to RX.
- Both operations require revision 4. They release all local pins and
  replace RX. Use them directly in the outer loop with constant indices.
  Each read needs a preceding write to the same byte during the iteration.
  An abort restarts the loop. The compiler does not rely on SRAM power-up data.

## Timing checks

Clock bounds start at the release row and end when control returns to it.
The analysis adds row costs, merges possible branch lengths and counts
each repeat iteration, including counter overhead. It considers normal
execution without asynchronous guard exits. Bounds are conservative because
tests on the same byte may be correlated. Pin waits and external transfers
have no finite upper bound without an arrival guarantee. A timeout may
cancel the work before the normal path completes.

Two optional declarations follow the core `clock` declaration.

| Declaration | Check |
| --- | --- |
| `budget 1us;` | Every normal path through the loop must fit within 60 clocks at 60 MHz. An unbounded path fails the check. |
| `spi_clock 5MHz;` | On paths that send a reply, the first transmit descriptor must issue before the next falling edge after the last command sample. |

For both SPI examples, two ordinary rows prepare the reply. The transfer
descriptor issues on the third clock after the last sample. An edge observed
on that same clock would be missed, so the required synchronized edge gap is
four clocks. At 60 MHz and 5 MHz SCK, a 50% duty cycle gives six clocks.
The compiler rounds fractional half periods down. An intervening pin wait
makes the reply latency unbounded and fails this check.

The SPI check covers this command-to-reply interval only. It assumes the
specified clock and duty cycle. Check select setup, later byte boundaries,
guard deadlines and board-level timing separately.

In Rust, `pe_compiler::compile_source(text, true)?.report` exposes `rows`,
`padding`, `fused`, `registers`, `buffers`, `free_bytes()`, `loop_clocks` and `reply`.
Each clock span has a `minimum` and a `maximum`. An unbounded maximum is
`None`. The reply span is absent when no command leads to a transmit.
The [standard library](stdlib.md) includes scheduled drivers that have no
structured loop. Their `loop_clocks` and `reply` fields are both `None`. Inline UART
and pulse operations in a user loop include the issue and data clocks in the
timing bounds.
