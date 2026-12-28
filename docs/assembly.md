# Assembly language

Write one program per channel. You can also [generate assembly from a protocol](language.md).
From the repository root, build the tools with `make`. Run `pec assemble`
to see each row address, 64-bit word and label. Use `-o` to save the raw image
for [the host loader](../tools/host.py).

```sh
make
target/release/pec assemble examples/spi_responder.asm
target/release/pec assemble examples/spi_responder.asm -o responder.bin
cmp responder.bin target/release/stdlib/spi_responder.bin
```

The [assembly source](../examples/spi_responder.asm) and
[library example](../examples/stdlib/spi_responder.pe) both produce 14 rows (112 bytes).
A successful `cmp` prints nothing. Run `make check-golden` to compare
all 23 named library binaries with the [frozen references](../test/golden).

## Rust assembler

The Cargo workspace contains a [typed ISA encoder](../crates/isa/src/lib.rs)
and a [two-pass assembler](../crates/assembler/src/lib.rs). Both use the Rust
standard library and build offline with Rust 1.75 or later and Cargo. Run
these commands from the project root.

```sh
cargo build --locked --release --bin pec
target/release/pec assemble examples/spi_responder.asm
target/release/pec assemble examples/spi_responder.asm -o responder.bin
cargo test --locked --workspace
```

Omit `-o` to see the full listing. The CLI also accepts the shorter
`pec FILE.asm -o FILE.bin`. Assembly errors include the input path and line.
For a macro expansion they also identify the macro and body line. Validation
finishes before the output file is opened.

The executable assembles text without Python. To prepare the named examples
as well, run `make`. It uses the [Rust compiler](language.md#native-compiler)
to lower the [standard library programs](../examples/stdlib)
to `.asm` files, then assembles each into a `.bin` under `target/release/stdlib/`.
Keep that directory beside
`pec` when copying the executable if you want names like `spi_query` to work.
The assembler reads the text at runtime and encodes every row in Rust.

```sh
make
target/release/pec assemble spi_query -o query.bin
target/release/pec compile examples/stdlib/i2c_400k.pe -o writer.asm
target/release/pec assemble writer.asm -o writer.bin
```

Rust callers can depend on `pe-assembler` by path and use
`pe_assembler::assemble(text)`. The returned program contains `words`,
`labels` in definition order and a source `locations` entry per row.
`program.image()` returns the loader bytes. The lower-level `pe-isa` crate
accepts resolved row addresses through `Instruction::encode(pc, rows, hit)`.
`Crc::encode(pc, rows)` returns all four setup words. Passing the final
row count lets the ISA check dispatch targets and shared SRAM boundaries.

See [verification and benchmarking](../test/README.md#rust-assembler) for
the binary comparisons, CLI timing and in-process measurements.

## First program

This loop transmits bytes from the host FIFO on P0. It uses three rows.

```asm
    nop pins=---0                  ; drive P0 low
ready:
    pull when=tx                   ; wait for a host byte and load TX
    pulses pin=P0 period=75 zero_high=21 one_high=42 hit=ready
```

Instructions and names are case-sensitive. Separate operands with whitespace
and keep each `name=value` together. A semicolon starts a comment. Write numbers
as decimal, `0x` hex or `0b` binary. Underscores can separate digits.
Durations are in project clocks. Pin numbers are local to each channel.

A label like `ready:` names the next row. It can share a line with an
instruction. Branch targets can be forward or backward labels or absolute
row numbers. Start at row 0 and keep every target inside the program, including
the last instruction's fall-through. End with `halt` or an explicit branch.

## Ordinary rules

Write a mnemonic, its operand if required, then optional named fields.
A rule evaluates once per clock. On a match it commits all actions together
and goes to `hit` (default next row). On a miss it goes to `miss` (default
same row) without committing the actions.

| Mnemonics | Operand |
| --- | --- |
| `nop`, `pull`, `push`, `copy`, `dec`, `halt` | None |
| `load`, `set_count`, `dispatch` | Byte literal, loop count or dispatch mask |
| `mark` | 0 or 1 |
| `save`, `restore`, `xor`, `add`, `cmp` | Register `R0` through `R3` |
| `wait` | Predicate, shorthand for `nop when=...` |

| Field | Values |
| --- | --- |
| `when` | `always` (default), `tx`, `space`, `count`, `peer`, `equal`, `captured`, `after:N`, `pins:NOW[:PREV]`, `byte:VALUE` or `byte:MASK:VALUE`. Prefix with `!` to negate |
| `pins` | Four output symbols in P3..P0 order. Use `0`, `1`, `z` (release) or `-` (hold) |
| `send` | `msb:P0`, `lsb:P0`, `od:P0` or `none:P0` with the chosen pin |
| `sample` | `msb:P0`, `lsb:P0`, `none:P0` with the chosen pin, or `clear` |
| `hit`, `miss` | Label or row number |

Input patterns use `0`, `1` or `-` (ignore) in P3..P0 order. The current
pattern comes first. For example, `wait pins:---1:---0 sample=msb:P1`
samples P1 on a rising P0 edge. A byte mask selects the bits to compare.
The SPI responder uses `dispatch 3 when=byte:0xfc:0xa0 hit=table miss=unknown`
to branch to `table | (RX & 3)` for commands A0 through A3.

Omit a disabled shift to leave its pin selector at zero. Use `none:P1`
to preserve the selector while disabling the shift, as in the slow SPI
controller's last edge.

## Guards and descriptors

Use named operands, including for required parameters. Flags use 0 and 1. A descriptor
holds its row until completion. See [execution and timing](architecture.md)
and [packet operations](packets.md) for the hardware constraints.

```asm
    watch abort=1--- on_abort=stop timeout=60_000 on_timeout=stop
    transfer source=edge clock=P0 rx=P1 finish_on_sample=1
    push when=space
stop:
    halt
```

- `watch` accepts an input pattern `abort=NOW[:PREV]` with `on_abort` and
  a deadline `timeout` with `on_timeout`. Bare `watch` disarms both guards.
- `transfer`, `wait_level`, `pulses`, `capture` and `read_capture` use the
  revision 3 engines. Use local pins `P0` through `P3`.
- `link`, `crc`, `receive_packet`, `send_packet`, `store_packet`, `read_packet`,
  `fill_packet`, `drain_packet` and `packet_meta` use revision 4. Write
  symbolic operands without quotes, such as `mode=usb`, `pid=tx` or
  `field=length`. A four-byte store uses `data=11223344` in increasing
  address order. Packet addresses count bytes. Code and packets share
  2 KiB on each channel. The `crc` instruction emits four rows.

## Constants, macros and alignment

```asm
.const DEFAULT 0xff
.macro respond value
    load $value hit=reply
.endm

    respond $DEFAULT
reply:
    transfer source=edge mode=3 clock=P0 tx=P2
    halt
```

Define constants and macros before use. A constant holds one token. Macro
arguments are positional and substitute into operands with `$name`. Macro
bodies may contain multiple instructions. Keep labels, directives and calls
to other macros outside the body. The assembler reports errors at the call
site and includes the macro body line.

Use `.align 4` immediately before a four-entry dispatch table's label.
It inserts `halt` rows until the next row address is a multiple of four.
The alignment must be a power of two from 1 to 256. Branch around any padding
that execution should skip. Each row, including padding, consumes eight bytes.
