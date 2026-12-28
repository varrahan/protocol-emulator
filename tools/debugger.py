# SPDX-License-Identifier: Apache-2.0
"""Run and debug protocol images without an HDL simulator."""
import argparse
from cmd import Cmd
import os
from pathlib import Path
import subprocess

from tools.simulator import Simulator, check, mnemonic
from tools.waveform import write_html, write_vcd

PEC = Path(__file__).resolve().parents[1] / "target" / "release" / ("pec.exe" if os.name == "nt" else "pec")


def integer(token):
    return int(token, 0)


def byte(token):
    return check(integer(token), 8)


def positive(token):
    n = integer(token)
    if n < 1:
        raise ValueError("expected a positive count")
    return n


class Image:
    """Resolve a channel image and carry optional symbols into both debuggers."""

    def __init__(self, path):
        path = Path(path)
        self.name = path.name
        self.hz = 60_000_000
        self.pins, self.registers, self.labels = {}, {}, {}
        self.listing = []
        suffix = path.suffix.lower()
        if suffix == ".bin":
            self.data = path.read_bytes()
            for word in Simulator(self.data).words:
                self.listing.append([None, mnemonic(word), f"{word:016x}"])
            return
        if suffix not in (".pe", ".asm"):
            raise ValueError("expected .pe, .asm or .bin input")
        source = path.read_text(encoding="utf-8").splitlines()
        command = "compile" if suffix == ".pe" else "assemble"
        try:
            result = subprocess.run([PEC, command, path.resolve(), "--debug-info"],
                                    capture_output=True, text=True, encoding="utf-8")
        except FileNotFoundError as exc:
            raise ValueError("pec is missing. Run 'make toolchain' from the project root.") from exc
        if result.returncode:
            raise ValueError(result.stderr.strip() or "pec failed to build the program")
        data = bytearray()
        for record in result.stdout.splitlines():
            kind, *fields = record.split(maxsplit=3)
            if kind == "clock":
                self.hz = int(fields[0])
            elif kind == "pin":
                self.pins[fields[0]] = int(fields[1])
            elif kind == "register":
                self.registers[fields[0]] = fields[1]
            elif kind == "label":
                self.labels[fields[0]] = int(fields[1])
            elif kind == "row":
                word, line, row = fields
                data.extend(bytes.fromhex(word))
                if row.startswith(".align"):
                    row = "halt  ; alignment"
                self.listing.append([int(line), row, source[int(line) - 1].strip()])
            else:
                raise ValueError(f"unknown pec debug record {kind!r}")
        self.data = bytes(data)

    def spi_pins(self):
        roles = ("SCK", "MOSI", "MISO", "CS")
        if self.pins and not all(role in self.pins for role in roles):
            raise ValueError("--spi needs SCK, MOSI, MISO and CS pin names")
        return [1 << self.pins.get(role, i) for i, role in enumerate(roles)]


class Stimulus:
    """One byte per clock. Bits 3..0 are external pins and bit 4 is peer."""

    def __init__(self, pins=0):
        self.idle = check(pins, 4)
        self.levels = bytearray()
        self.frames = []

    def hold(self, ticks, pins, peer=0):
        value = check(pins, 4) | check(peer, 1) << 4
        self.levels.extend(bytes([value]) * ticks)

    @classmethod
    def from_file(cls, path, pins):
        plan = cls(pins)
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            tokens = line.partition("#")[0].split()
            if not tokens:
                continue
            try:
                if len(tokens) not in (2, 3):
                    raise ValueError("expected clocks pins [peer]")
                plan.hold(positive(tokens[0]), *map(integer, tokens[1:]))
            except ValueError as exc:
                raise ValueError(f"{path}:{i}: {exc}") from exc
        if not plan.levels:
            raise ValueError("empty stimulus")
        return plan

    @classmethod
    def spi(cls, image, commands, half):
        """Mode 0, active-low CS. Sample the target just before each rising edge."""
        clock, mosi, miso, cs = image.spi_pins()
        plan = cls(cs)
        plan.hold(6, cs)
        for command in commands:
            start = len(plan.levels)
            plan.hold(9, 0)
            samples = []
            for bit in range(16):
                level = mosi if bit < 8 and command & (128 >> bit) else 0
                plan.hold(half, level)
                if bit >= 8:
                    samples.append(len(plan.levels) - 1)
                plan.hold(half, level | clock)
            plan.frames.append((start, len(plan.levels), command, miso, samples))
            plan.hold(9, cs)
        return plan

    def decode(self, trace):
        for start, end, command, mask, samples in self.frames:
            if end > len(trace):
                break
            value = 0
            for i in samples:
                if not trace[i].oe & mask:
                    value = None
                    break
                value = value << 1 | int(bool(trace[i].drive & mask))
            yield dict(start=start, end=end, command=command, reply=value)


class Debugger:
    def __init__(self, image, plan, *, cycles=None, tx=()):
        self.image, self.plan = image, plan
        self.tx = tuple(tx)
        self.limit = cycles or len(plan.levels) or 1000
        self.breaks = set()
        self.watches = set()
        self.reset()

    def reset(self):
        self.sim = Simulator(self.image.data, pins=self.plan.idle, tx=self.tx)
        self.trace = []
        self.override = None
        self.reason = "start"

    def resolve(self, target):
        if target.startswith(":"):
            line = positive(target[1:])
            for pc, (number, _, _) in enumerate(self.image.listing):
                if number == line:
                    return pc
            raise ValueError(f"no instruction on line {line}")
        pc = self.image.labels[target] if target in self.image.labels else integer(target)
        if not 0 <= pc < len(self.sim.words):
            raise ValueError("row outside image")
        return pc

    def value(self, name):
        name = self.image.registers.get(name, name).lower()
        if name in ("r0", "r1", "r2", "r3"):
            return self.sim.regs[int(name[1])]
        if name in ("rx", "tx", "pc", "oe", "drive", "mark", "cause", "remaining",
                    "age", "count", "equal", "busy", "width", "captured"):
            return getattr(self.sim, name)
        raise ValueError(f"unknown watch {name!r}")

    def advance(self, clocks=None, *, instruction=False):
        """A bounded continue, a single retirement or an exact clock count."""
        s = self.sim
        stop = min(self.limit, s.cycle + clocks) if clocks is not None else self.limit
        while s.running and s.cycle < stop:
            before = {key: self.value(key) for key in self.watches}
            pins = self.plan.levels[s.cycle] if s.cycle < len(self.plan.levels) else self.plan.idle
            snap = s.step(self.override if self.override is not None else pins & 15,
                          peer=bool(pins & 16))
            self.trace.append(snap)
            if not s.running:
                break
            changed = [key for key, value in before.items() if self.value(key) != value]
            if changed:
                self.reason = "changed " + ", ".join(sorted(changed))
                return
            if snap.retired or snap.pc != snap.row or snap.event in ("abort", "timeout"):
                if instruction:
                    self.reason = snap.event
                    return
                if clocks is None and s.pc in self.breaks:
                    self.reason = f"breakpoint {s.pc}"
                    return
        self.reason = s.fault or ("halt" if s.done else "cycle limit" if s.cycle == self.limit else "step")

    def listing(self, pc):
        number, text, _ = self.image.listing[pc]
        line = f"L{number}" if number else ""
        return f"{pc:03d}  {line:>5}  {text}"

    def state(self):
        s = self.sim
        regs = " ".join(f"R{i}={v:02x}" for i, v in enumerate(s.regs))
        return (f"clock {s.cycle}  {self.reason}  RX={s.rx:02x} TX={s.tx:02x}  {regs}\n"
                f"pins={s.sync:04b} drive={s.drive:04b} oe={s.oe:04b}  count={s.count} "
                f"age={s.age} deadline={s.remaining} cause={s.cause}\n"
                f"> {self.listing(s.pc)}")


class Shell(Cmd):
    prompt = "pe> "

    def __init__(self, debugger):
        super().__init__()
        self.db = debugger
        self.intro = debugger.state() + "\nType help for commands."

    def emptyline(self):
        pass

    def onecmd(self, line):
        try:
            return super().onecmd(line)
        except (ValueError, OSError) as exc:
            self.stdout.write(f"{exc}\n")

    def do_step(self, arg):
        """step [N]  Advance N clocks (default one)."""
        self.db.advance(positive(arg or "1"))
        self.do_state("")

    def do_next(self, arg):
        """next  Finish the current instruction or stop at an interrupt."""
        self.db.advance(instruction=True)
        self.do_state("")

    def do_continue(self, arg):
        """continue  Run until a breakpoint, watch change, stop or cycle limit."""
        self.db.advance()
        self.do_state("")

    def do_break(self, arg):
        """break ROW|LABEL|:LINE  Toggle a breakpoint before the destination executes."""
        pc = self.db.resolve(arg)
        self.db.breaks.symmetric_difference_update({pc})
        self.stdout.write(f"breakpoints {sorted(self.db.breaks)}\n")

    def do_watch(self, arg):
        """watch NAME  Toggle a change watch, e.g. R0, sum, rx, tx, oe, pc, cause."""
        self.db.value(arg)
        self.db.watches.symmetric_difference_update({arg})
        self.stdout.write(f"watching {sorted(self.db.watches)}\n")

    def do_list(self, arg):
        """list  Show rows, source lines, labels and breakpoints."""
        for i in range(len(self.db.sim.words)):
            labels = " ".join(k for k, v in self.db.image.labels.items() if v == i)
            prefix = ("*" if i in self.db.breaks else " ") + (">" if i == self.db.sim.pc else " ")
            self.stdout.write(f"{prefix} {self.db.listing(i)}  {labels}\n")

    def do_state(self, arg):
        """state  Show next row, pins, registers, guards and FIFO contents."""
        self.stdout.write(self.db.state() + "\n")
        s = self.db.sim
        self.stdout.write(f"TX FIFO {list(s.tx_fifo)}  RX FIFO {list(s.rx_fifo)}\n")

    def do_memory(self, arg):
        """memory ADDRESS [COUNT]  Inspect SRAM bytes."""
        args = arg.split()
        if len(args) not in (1, 2):
            raise ValueError("expected ADDRESS [COUNT]")
        start = check(integer(args[0]), 11)
        count = positive(args[1]) if len(args) == 2 else 16
        self.stdout.write(self.db.sim.memory[start:start+count].hex(" ") + "\n")

    def do_pins(self, arg):
        """pins MASK|auto  Override external pins or resume scheduled inputs."""
        self.db.override = None if arg == "auto" else check(integer(arg), 4)

    def do_send(self, arg):
        """send BYTE  Queue a TX byte between clocks."""
        self.db.sim.send(byte(arg))

    def do_receive(self, arg):
        """receive  Pop one byte from the RX queue."""
        self.stdout.write(f"{self.db.sim.receive()}\n")

    def do_reset(self, arg):
        """reset  Replay from START, discarding the current trace and input overrides."""
        self.db.reset()
        self.do_state("")

    def do_quit(self, arg):
        """quit  End debugging and export requested traces."""
        return True

    do_EOF = do_quit
    do_s = do_step
    do_n = do_next
    do_c = do_continue
    do_b = do_break
    do_q = do_quit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="protocol, assembly or raw binary")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--spi", type=byte, nargs="+", metavar="BYTE", help="mode 0 commands")
    mode.add_argument("--stimulus", type=Path, help="one clocks pins [peer] run per line")
    parser.add_argument("--half", type=positive, default=6, help="clocks per SPI half period")
    parser.add_argument("--pins", type=integer, default=0, help="idle input mask")
    parser.add_argument("--tx", type=byte, nargs="+", default=[], help="initial TX FIFO")
    parser.add_argument("--cycles", type=positive, help="stop after N clocks")
    parser.add_argument("--hz", type=positive, help="override trace frequency")
    parser.add_argument("--debug", action="store_true", help="start the interactive debugger")
    parser.add_argument("--html", type=Path, help="write an offline waveform viewer")
    parser.add_argument("--vcd", type=Path, help="write a VCD trace")
    args = parser.parse_args(argv)
    try:
        paths = [p for p in (args.source, args.stimulus, args.html, args.vcd) if p]
        if len({p.resolve() for p in paths}) != len(paths):
            parser.error("input and output paths must be distinct")
        image = Image(args.source)
        if args.hz:
            image.hz = args.hz
        if args.spi:
            plan = Stimulus.spi(image, args.spi, args.half)
        elif args.stimulus:
            plan = Stimulus.from_file(args.stimulus, args.pins)
        else:
            plan = Stimulus(args.pins)
        db = Debugger(image, plan, cycles=args.cycles, tx=args.tx)
        if args.debug:
            Shell(db).cmdloop()
        else:
            db.advance()
        frames = list(plan.decode(db.trace))
        for frame in frames:
            result = "undriven" if frame["reply"] is None else f"0x{frame['reply']:02X}"
            print(f"0x{frame['command']:02X} -> {result}")
        print(db.state())
        if db.trace and args.html:
            write_html(args.html, image, db.trace, frames)
        if db.trace and args.vcd:
            write_vcd(args.vcd, db.trace, image.hz)
        if db.sim.fault:
            parser.exit(1, f"channel fault at row {db.sim.pc}: {db.sim.fault}\n")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
