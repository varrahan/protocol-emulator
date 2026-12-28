# Protocol language

A `.pe` file describes one program for one channel. The
[compiler](../crates/compiler/src/lib.rs) generates [text assembly](assembly.md), then
uses the [Rust assembler](../crates/assembler/src/lib.rs) to resolve labels, validate the layout and encode
the image. Each instruction occupies one big-endian 64-bit row.

Choose a [standard library profile](stdlib.md) with a statement such as
`use uart.tx(baud=115200, pin=P0);` directly after `clock` for a complete
channel program. A [behavior tree](behavior-trees.md) can also own the channel
and run a single transaction per start. The following sections describe writing
your own loop.

## Native compiler

Use Rust 1.75 or later with Cargo. The executable contains the parser,
optimizer, all standard library generators, assembler and ISA encoder.
It can compile a file from any directory without Python or generated files.

```sh
make
target/release/pec compile examples/spi_responder.pe --report -o responder.bin
target/release/pec compile examples/stdlib/usb_button.pe -o button.asm
target/release/pec compile examples/buffer_check.pe --no-opt --report
```

With no output path, `pec compile` prints the assembly. With `-o` or
`--output`, it writes assembly for an `.asm` suffix and a raw channel image
otherwise. `-S` forces assembly. `--report` sends timing and resource usage to
standard error. `--no-opt` disables row fusion and register reuse, retaining
address layout, timing analysis, guard handling and all hardware checks.
Invalid source reports the file, line and column before any output is written.

For a Rust application, add a path dependency on `crates/compiler` under
the name `pe-compiler`. Call `pe_compiler::compile_source(source, true)` for
the optimized path. The returned `Compilation` contains `assembly`,
`program`, `pins`, `report` and `source_lines`. The last maps every
physical row to a one-based source line. Call `program.image()` for the
big-endian bytes. `report.loop_clocks` and `report.reply` hold the clock
spans when applicable. See [timing and allocation](optimization.md).

## Compile the SPI responder

Run these commands from the repository root after `make`. The first command prints the
assembly. The next two save it and assemble it as a separate step.

```sh
target/release/pec compile examples/spi_responder.pe
target/release/pec compile examples/spi_responder.pe -o generated.asm
target/release/pec assemble generated.asm -o responder.bin
```

A `.asm` output or `-S` selects assembly. Other output filenames select a raw
binary. Compare the direct build with the handwritten assembly and golden image using
`cmp`. Each comparison succeeds silently. All four images have 14 rows and
112 bytes.

```sh
target/release/pec compile examples/spi_responder.pe -o direct.bin
target/release/pec assemble examples/spi_responder.asm -o handwritten.bin
cmp responder.bin direct.bin
cmp responder.bin handwritten.bin
cmp responder.bin test/golden/spi_responder.bin
```

Use `--report` or the Rust library's `Compilation.report` to inspect the
optimized layout and timing. See [optimization and timing](optimization.md)
for examples and limits.

## Write a program

```text
protocol SampleEnable {
    clock 60MHz;
    input ENABLE = P3;
    output LED = P1;

    loop {
        wait ENABLE == HIGH;
        repeat 3 {
            if ENABLE == HIGH {
                LED = HIGH;
            } else {
                LED = LOW;
            }
            delay 100ns;
        }
        LED = Z;
        wait ENABLE == LOW;
    }
}
```

Use case-sensitive names, `//` comments and semicolons after simple statements.
Use decimal, hexadecimal (`0xA0`) or binary (`0b1010`) integers. Put the clock
first, then declarations, then a single `loop`. Optional declarations include
`buffer scratch[8];`, `budget 1us;` and `spi_clock 5MHz;`. Each iteration starts with
one row that releases all pins and clears the receive shifter. Persistent
byte variables keep their values across iterations.

- Map each input or output to a unique local pin from `P0` to `P3`. Assign
  `HIGH`, `LOW` or `Z` (release) to outputs.
- `wait` tests synchronized inputs until they match. Combine level comparisons
  with `&&` to test several pins on the same clock. An `if` tests once and
  branches. The `else` block is optional.
- `repeat N` executes its block 1 to 255 times. It uses the channel's single
  loop counter. Repeat blocks cannot nest. Each iteration adds one decrement
  and one counter test after the body.
- Declare frequency in `Hz`, `kHz` or `MHz`. The declaration tells the compiler
  how to convert times. Set the physical clock separately. Durations accept
  `cycles`, `ns`, `us`, `ms` or `s` and must give a whole number of clocks.
  A delay consumes 1 to 65,536 clocks. At 60 MHz, `delay 100ns;` consumes
  six clocks. A following output assignment takes its own clock. Inspect the
  generated rows when budgeting time between pin changes.

## Receive a command and reply

The [SPI responder](../examples/spi_responder.pe) implements an eight-bit,
MSB-first mode 0 target. Bind the names `SCK` and `MOSI` to inputs and `MISO`
to an output. The select input can have any name. Use an explicit wait to
recognize selection and a guard to detect deselection.

```text
protocol Echo {
    clock 60MHz;
    input SCK = P0;
    input MOSI = P1;
    output MISO = P2;
    input CS = P3;

    loop {
        wait CS == LOW && SCK == LOW;
        abort when CS == HIGH;
        timeout 1ms;
        let command = spi.receive(8);
        spi.send(command);
        wait CS == HIGH;
    }
}
```

`let` names the byte in the receive shifter. Use at most one SPI receive
directly in the outer loop. The hardware completes it on the eighth rising edge.
`spi.send(value)` accepts a byte literal, the received byte or a persistent
variable. A reply launches on the next falling edge. A send before receiving
presents the first bit at issue with SCK idle low.

The responder uses `match command` with arms of the form
`0xA1 => spi.send(0xA5);` and one required `default => spi.send(0xFF);`.
An aligned, consecutive power-of-two range with at least two entries becomes
a masked dispatch and an aligned table. For A0 through A3, the low two bits
select one of four replies. Other sets use comparisons in source order.
All arms share a transmit descriptor. Leave enough clocks between the last
command sample and the first reply edge for the longest path to issue that
descriptor. Declare `spi_clock 5MHz;` to check that the first reply can issue
before the next synchronized edge at a 50% duty cycle.

## Guards and state

Place `abort when` and `timeout` directly in the loop. Use either one or put
them together in that order. One WATCH row arms the guards for the rest of
the iteration. A timeout accepts 1 to 65,535 clocks. At 60 MHz, `1ms` is
60,000 clocks.

A matching abort releases the pins and restarts the loop. With both guards,
a timeout releases the pins and waits for the abort condition before
restarting. For SPI this keeps the target idle until CS goes high. With a
timeout alone, the loop restarts immediately. The hardware gives abort
priority on a tie. The compiler reuses a matching final wait as the recovery
path or inserts a separate recovery path as needed.

The [accumulator](../examples/spi_accumulator.pe) declares `var sum = 0;`
before the loop, then executes `sum += command;` and `spi.send(sum);`.
Variables with disjoint lifetimes can share R0 through R3. The compiler
rejects programs that need more than four registers at once. Each register
starts at zero on channel start. Use `=`, `+=` or `^=` with the current RX byte
for assignment, addition modulo 256 or XOR. Compare the received byte with
a literal or variable using `==` or `!=` in an `if`.

Declare a byte array with `buffer scratch[8];` before the loop. In the outer
loop, `scratch[0] = command;` stores the current byte and `let saved = scratch[0];`
reads it back into RX. Use constant indices and write a byte before reading it
in the same iteration. **Every buffer access releases the pins and replaces
RX.** The [buffer example](../examples/buffer_check.pe) shows the full sequence.

Inside a loop, [inline library operations](stdlib.md#inline-operations)
send UART bytes and custom pulses on a declared output. Use
[assembly](assembly.md) for other transfer formats, packet engines and
explicit scheduling of parallel actions. See [the hardware guide](architecture.md)
for instruction timing and the 256-row channel limit.
