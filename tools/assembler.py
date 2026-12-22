"""Assembler for the two independent 256 x 64 match-action tables.

Programs are Python builders, so loops, parameters and constants cost no extra
on-chip machinery. Only the resulting big-endian bytes are needed on the host.
"""
import argparse
from pathlib import Path

KEYS = ("always", "pins", "after", "tx", "space", "byte", "count", "peer")
REGISTER_OPS = ("save", "restore", "xor", "add", "cmp")
AUX = ("nop", "pull", "push", "load", "copy", "set_count", "dec",
       "dispatch", "halt", "mark") + REGISTER_OPS
WATCH = 15
SEND = ("none", "msb", "lsb", "od")
SAMPLE = ("none", "msb", "lsb", "clear")


def check(value, width):
    if not isinstance(value, int) or not 0 <= value < (1 << width):
        raise ValueError(f"{value!r} does not fit {width} bits")
    return value


def pattern(now, prev="----"):
    """Pin masks use P3..P0 order. '-' means don't care."""
    mask = value = 0
    if len(now) != 4 or len(prev) != 4:
        raise ValueError("expected four pins per pattern")
    for c in prev + now:
        if c not in "01-":
            raise ValueError(f"invalid input symbol {c!r}")
        mask = (mask << 1) | (c != "-")
        value = (value << 1) | (c == "1")
    return (mask << 8) | value


class Program:
    def __init__(self):
        self.rows = []
        self.labels = {}
        self.timeout_targets = {}

    def label(self, name):
        if not name or name in self.labels:
            raise ValueError(f"duplicate or empty label {name!r}")
        self.labels[name] = len(self.rows)

    def watch(self, *, abort=0, on_abort=None, timeout=0, on_timeout=None, hit=None):
        """Arm independent pin and deadline guards. No arguments disarm both."""
        pc = check(len(self.rows), 8)
        check(abort, 16)
        check(timeout, 16)
        if abort and not abort >> 8:
            raise ValueError("abort pattern needs at least one significant bit")
        if bool(abort) != (on_abort is not None):
            raise ValueError("supply abort pattern and on_abort together")
        if bool(timeout) != (on_timeout is not None):
            raise ValueError("supply timeout in clocks and on_timeout together")
        payload = (timeout << 32) | (abort << 16) | (WATCH << 8)
        self.rows.append((pc+1 if hit is None else hit, on_abort if abort else 0, payload))
        if timeout:
            self.timeout_targets[pc] = on_timeout

    def _extended(self, kind, hit, fields):
        # Unlike ordinary rules, 55..48 is descriptor data. Hardware holds
        # the current row until completion. No software miss target is used.
        pc = check(len(self.rows), 8)
        self.rows.append((pc+1 if hit is None else hit, 0,
                          fields | (1 << 12) | (WATCH << 8) | (kind << 1)))

    # Revision 4 packet commands share the extended descriptor escape.
    # Byte addresses count from the bottom of the channel's 2 KiB SRAM.
    def _packet(self, op, fields=0, *, flag=False, hit=None, address=None, count=0):
        if address is not None:
            check(address, 11)
            check(count, 11)
            if address + count > 2048:
                raise ValueError("packet crosses end of SRAM")
            fields |= address << 13
        self._extended(7, hit, fields | (op << 4) | check(flag, 1))

    def link(self, mode, *, period=None, msb=False, invert=False, stuff=None,
             sync=None, turnaround=120, collision=False, hit=None):
        """Set line coding. Framed modes add sync, checks and termination."""
        raw = ("nrz", "nrzi", "manchester", "external")
        framed = {"usb": 1, "ethernet": 2, "sni": 3}
        kind = framed[mode] if mode in framed else raw.index(mode)
        fixed = 40 if mode == "usb" else 6
        if period is None:
            period = fixed
        if stuff is None:
            stuff = 6 if mode == "usb" else 0
        if period < 4 or (kind == 2 and period % 2) or (stuff and kind != 1):
            raise ValueError("invalid line period or stuffing mode")
        if collision and kind != 3:
            raise ValueError("collision detection uses external clock mode")
        if mode in framed and (msb or invert or period != fixed or sync is not None or
                               (mode == "usb" and (stuff != 6 or turnaround < 80))):
            raise ValueError("invalid framed link parameters")
        self._packet(0, (kind << 13) | ((mode in framed) << 15) |
                     (check(msb, 1) << 16) | (check(invert, 1) << 17) |
                     (check(stuff, 3) << 18) | (check(period, 8) << 21) |
                     ((sync is not None) << 29) | (check(sync or 0, 8) << 30) |
                     (check(turnaround, 8) << 38) | (check(collision, 1) << 46), hit=hit)

    def crc(self, width=0, taps=0, seed=0, xorout=0, residue=0):
        """Set right-shifting CRC parameters, in serial feedback order."""
        if not 0 <= width <= 32:
            raise ValueError("CRC width must be 0..32")
        for v in (taps, seed, xorout, residue):
            check(v, width)
        if width and not taps >> (width-1):
            raise ValueError("reflected polynomial must include its highest bit")
        self._packet(1, (width << 45) | (taps << 13))
        for op, value in enumerate((seed, xorout, residue), 2):
            self._packet(op, value << 13)

    def receive_packet(self, address, capacity, *, hit=None):
        """Receive to SRAM. Capacity includes the on-wire CRC, excluding sync and PID."""
        if not capacity:
            raise ValueError("empty receive buffer")
        self._packet(5, capacity << 24, address=address, count=capacity, hit=hit)

    def send_packet(self, address, length=None, *, pid=0, hit=None):
        """Use length=None to reuse a successful reception at this address."""
        dynamic_pid = pid == "tx"
        p = 0 if dynamic_pid else check(pid, 8)
        if p and ((p >> 4) ^ (p & 15) != 15 or not p & 3):
            raise ValueError("invalid USB PID")
        n = 0 if length is None else length
        self._packet(6, (n << 24) | (p << 35) | (dynamic_pid << 43),
                     address=address, count=n, flag=length is None, hit=hit)

    def store_packet(self, address, data=None, *, hit=None):
        """Write TX to one byte, or a four-byte literal in increasing address order."""
        if data is None:
            self._packet(7, address=address, count=1, flag=True, hit=hit)
        else:
            if not isinstance(data, (bytes, bytearray)) or len(data) != 4:
                raise ValueError("literal must be four bytes")
            self._packet(7, int.from_bytes(data, "little") << 24, address=address,
                         count=4, hit=hit)

    def read_packet(self, address, *, hit=None):
        """Read one SRAM byte to the ordinary RX register."""
        self._packet(8, address=address, count=1, hit=hit)

    def fill_packet(self, address, length, *, hit=None):
        """Block until length bytes have been consumed from the host TX queue."""
        if not length:
            raise ValueError("empty fill")
        self._packet(9, length << 24, address=address, count=length, hit=hit)

    def drain_packet(self, address, length=None, *, hit=None):
        """Publish a validated payload, or explicitly copy a fixed byte range."""
        if length == 0:
            raise ValueError("empty drain")
        n = 0 if length is None else length
        self._packet(10, n << 24, address=address, count=n,
                     flag=length is None, hit=hit)

    def packet_meta(self, field, *, hit=None):
        """Read a metadata byte to RX. Packet commands otherwise return zero or status."""
        n = ("status", "length", "length_hi", "pid", "valid", "base", "base_hi").index(field)
        self._packet(11, n << 13, hit=hit)

    def transfer(self, first=1, second=1, *, bits=8, clock=None, tx=None, rx=None,
                 mode=0, lsb=False, source="timer", select=None, sample_delay=0,
                 open_drain=False, release=False, finish_on_sample=False, hit=None):
        """One issue clock, then 1..8 two-phase shifts. Pin numbers are local."""
        kind = ("timer", "edge", "stretch").index(source)
        check(first-1, 12)
        check(second-1, 12)
        check(bits-1, 3)
        check(mode, 2)
        check(sample_delay, 4)
        for pin in (clock, tx, rx, select):
            if pin is not None:
                check(pin, 2)
        if all(pin is None for pin in (clock, tx, rx)):
            raise ValueError("transfer has no signal")
        if kind and clock is None:
            raise ValueError("external and stretching transfers need a clock pin")
        if kind == 1 and (first, second) != (1, 1):
            raise ValueError("external clock determines phase duration")
        if select is not None and kind:
            raise ValueError("automatic select requires timer mode")
        drivers = [p for p in (clock, tx, select) if p is not None]
        if len(set(drivers)) != len(drivers) or (rx is not None and rx in (clock, select)):
            raise ValueError("conflicting pin assignment")
        if sample_delay and (kind or mode & 1 or rx is None or sample_delay >= second):
            raise ValueError("delay must fit the second phase of a timed CPHA=0 read")
        if release and (not kind or tx is None):
            raise ValueError("release requires external or stretched TX")
        if finish_on_sample and (kind != 1 or mode & 1 or rx is None):
            raise ValueError("early finish requires an external CPHA=0 sample")
        if open_drain and tx is None:
            raise ValueError("open drain requires a transmit pin")
        if kind == 2:
            if mode != 1 or (tx is not None and (not open_drain or first < 2)):
                raise ValueError("stretch needs mode 1, open-drain TX and two low clocks")
        fields = (((first-1) << 36) | ((second-1) << 24) | ((bits-1) << 21)
                  | ((clock or 0) << 19) | ((tx or 0) << 17) | ((rx or 0) << 15)
                  | (mode << 13) | (check(lsb, 1) << 7)
                  | ((clock is not None and kind != 1) << 6)
                  | ((tx is not None) << 5) | ((rx is not None) << 4)
                  | check(open_drain, 1) | (sample_delay << 48)
                  | (check(finish_on_sample, 1) << 52) | (check(release, 1) << 53))
        if select is not None:
            fields |= (1 << 55) | (select << 53)
        self._extended(kind, hit, fields)

    def capture(self, pin, *, high=True, minimum=1, hit=None):
        """Arm a one-shot input pulse measurement while normal rules run."""
        if not minimum:
            raise ValueError("minimum width must be positive")
        self._extended(3, hit, (check(minimum, 16) << 32) |
                       (check(pin, 2) << 19) | (check(high, 1) << 14))

    def read_capture(self, *, high_byte=False, hit=None):
        """Copy one byte of a completed pulse width into RX."""
        self._extended(5, hit, check(high_byte, 1))

    def wait_level(self, pin, level, clocks=1, *, hit=None):
        """Wait for consecutive synchronized samples at the requested level."""
        self._extended(6, hit, (check(clocks-1, 12) << 36) |
                       (check(pin, 2) << 19) | (check(level, 1) << 14))

    def pulses(self, pin, period, zero_high, one_high, *, bits=8, lsb=False, hit=None):
        """Generate a fixed-period train with TX-dependent active-high width."""
        if not 0 < min(zero_high, one_high) <= max(zero_high, one_high) < period:
            raise ValueError("pulse widths must fit inside the period")
        self._extended(4, hit, (check(one_high-1, 8) << 48)
                       | (check(zero_high-1, 12) << 36) | (check(period-1, 12) << 24)
                       | (check(bits-1, 3) << 21) | (check(pin, 2) << 19)
                       | (check(lsb, 1) << 7) | (1 << 6))

    def emit(self, when="always", arg=0, *, hit=None, miss=None, pins="----",
             send=("none", 0), sample=("none", 0), op="nop", imm=0):
        """On a match, commit all actions and jump. A miss defaults to waiting."""
        pc = len(self.rows)
        check(pc, 8)
        invert = when.startswith("!")
        name = when[1:] if invert else when
        key = KEYS.index("peer" if name in ("equal", "captured") else name)
        if name == "after":
            arg -= 1  # First evaluation has age zero.
        elif KEYS[key] not in ("byte", "pins") and arg != 0:
            raise ValueError("predicate has no argument")
        elif name == "equal":
            arg = 1
        elif name == "captured":
            arg = 2
        if len(pins) != 4:
            raise ValueError("expected four output symbols")
        static = sum("-01z".index(c) << (2*i) for i, c in enumerate(pins[::-1]))
        tx, tx_pin = send
        rx, rx_pin = sample
        check(tx_pin, 2)
        check(rx_pin, 2)
        if tx != "none" and pins[3-tx_pin] != "-":
            raise ValueError("serial and static outputs drive the same pin")
        if op in REGISTER_OPS:
            check(imm, 2)
        elif imm and op not in ("mark", "load", "dispatch", "set_count"):
            raise ValueError("operation has no immediate")
        if op == "mark":
            check(imm, 1)
        if op == "halt":
            if static or tx != "none" or rx != "none" or hit is not None:
                raise ValueError("halt releases all pins and has no hit target")
            hit = pc
        payload = ((invert << 47) | (key << 44) | (check(arg, 16) << 28)
                   | (static << 20) | (tx_pin << 18) | (SEND.index(tx) << 16)
                   | (rx_pin << 14) | (SAMPLE.index(rx) << 12)
                   | (AUX.index(op) << 8) | check(imm, 8))
        self.rows.append((pc+1 if hit is None else hit, pc if miss is None else miss, payload))

    def words(self):
        if not self.rows:
            raise ValueError("empty table")

        def address(target):
            if isinstance(target, str):
                if target not in self.labels:
                    raise ValueError(f"undefined label {target!r}")
                target = self.labels[target]
            if not isinstance(target, int) or not 0 <= target < len(self.rows):
                raise ValueError(f"target {target!r} outside program")
            return target

        words = []
        for pc, (hit, miss, payload) in enumerate(self.rows):
            target = address(hit)
            if pc in self.timeout_targets:
                payload |= address(self.timeout_targets[pc])
            if ((payload >> 8) & 15) == AUX.index("dispatch"):
                mask = payload & 255
                if target & mask:
                    raise ValueError("dispatch base overlaps mask")
                address(target | mask)
            words.append((target << 56) | (address(miss) << 48) | payload)
        for word in words:
            if (word >> 8) & 31 == 31 and (word & 14) == 14 and 5 <= (word >> 4) & 15 <= 10:
                if ((word >> 13) & 2047) < 8*len(words):
                    raise ValueError("packet overlaps instruction rows")
        return words

    def image(self):
        return b"".join(word.to_bytes(8, "big") for word in self.words())


def main():
    from examples.programs import EXAMPLES
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("program", choices=sorted(EXAMPLES))
    cli.add_argument("-o", "--output", type=Path, help="write a raw program image")
    args = cli.parse_args()
    program = EXAMPLES[args.program]()
    if args.output:
        args.output.write_bytes(program.image())
    else:
        for pc, word in enumerate(program.words()):
            labels = " ".join(k for k, v in program.labels.items() if v == pc)
            print(f"{pc:02x}  {word:016x}  {labels}")


if __name__ == "__main__":
    main()
