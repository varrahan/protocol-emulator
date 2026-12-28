# SPDX-License-Identifier: Apache-2.0
"""Clock-stepped model of one protocol channel, starting just after START."""
from collections import deque
from dataclasses import dataclass
from struct import iter_unpack

KEYS = ("always", "pins", "after", "tx", "space", "byte", "count", "peer")
AUX = ("nop", "pull", "push", "load", "copy", "set_count", "dec", "dispatch",
       "halt", "mark", "save", "restore", "xor", "add", "cmp")


def check(value, width):
    if not isinstance(value, int) or not 0 <= value < 1 << width:
        raise ValueError(f"{value!r} does not fit {width} bits")
    return value


@dataclass(frozen=True, slots=True)
class Sample:
    """One edge. Inputs and row are pre-edge, all execution state is post-edge."""
    cycle: int
    raw: int
    pins: int
    row: int
    pc: int
    event: str
    retired: bool
    drive: int
    oe: int
    rx: int
    tx: int
    regs: tuple
    count: int
    age: int
    equal: int
    mark: int
    remaining: int
    cause: int
    busy: bool
    tx_used: int
    rx_used: int
    width: int
    captured: bool
    done: bool
    fault: str


def mnemonic(word):
    """Compact disassembly for images without source text."""
    op = word >> 8 & 15
    imm = word & 255
    if op == 15:
        if not word & 4096:
            return f"watch {word >> 32 & 65535}"
        kind = imm >> 1 & 7
        if kind == 7:
            names = ("link", "crc", "seed", "xorout", "residue", "receive_packet",
                     "send_packet", "store_packet", "read_packet", "fill_packet",
                     "drain_packet", "packet_meta")
            code = imm >> 4
            return names[code] if code < len(names) else "reserved"
        return ("transfer timer", "transfer edge", "transfer stretch", "capture",
                "pulses", "read_capture", "wait_level")[kind]
    key = word >> 44 & 7
    predicate = KEYS[key]
    if key == 7:
        predicate = ("peer", "equal", "captured", "captured")[word >> 28 & 3]
    condition = "!" if word >> 47 & 1 else ""
    arg = f" R{imm & 3}" if op >= 10 else f" 0x{imm:02x}" if imm else ""
    return f"{AUX[op]}{arg} when={condition}{predicate} hit={word >> 56} miss={word >> 48 & 255}"


class Simulator:
    def __init__(self, program, *, pins=0, tx=()):
        image = bytes(program)
        if not image or len(image) > 2048 or len(image) % 8:
            raise ValueError("expected 1..256 complete 64-bit rows")
        self.words = [word for word, in iter_unpack(">Q", image)]
        self.memory = bytearray(image).ljust(2048, b"\0")
        self.tx_fifo, self.rx_fifo = deque(), deque()
        for value in tx:
            self.send(value)
        self.start(pins)

    def start(self, pins=0):
        """Reset execution state, preserving queued bytes and SRAM."""
        self.raw = self.meta = self.sync = self.prev = check(pins, 4)
        self.pc = self.cycle = self.age = self.count = self.rx = self.tx = 0
        self.regs = [0] * 4
        self.drive = self.oe = self.mark = self.equal = 0
        self.remaining = self.cause = self.abort = self.abort_pc = self.timeout_pc = 0
        self.busy = self.done = False
        self.fault = ""
        self.armed = self.measuring = self.captured = self.overflow = False
        self.width = 0
        self.packet_tick = 0

    @property
    def running(self):
        return not (self.done or self.fault)

    def send(self, value):
        if len(self.tx_fifo) >= 8:
            raise ValueError("TX FIFO full")
        self.tx_fifo.append(check(value, 8))

    def receive(self):
        return self.rx_fifo.popleft() if self.rx_fifo else None

    def _release(self):
        self.drive = self.oe = self.mark = self.age = 0
        self.busy = self.measuring = self.armed = False
        self.abort = self.remaining = self.packet_tick = 0

    def _pin(self, index, level, enable=True):
        bit = 1 << index
        self.drive = self.drive | bit if level else self.drive & ~bit
        self.oe = self.oe | bit if enable else self.oe & ~bit

    def _shift(self, pin, lsb, open_drain=False, drive=True):
        bit = self.tx & 1 if lsb else self.tx >> 7
        if drive:
            self._pin(pin, bit and not open_drain, not (open_drain and bit))
        self.tx = self.tx >> 1 if lsb else self.tx << 1 & 255

    def _sample(self, pin, lsb):
        bit = self.sync >> pin & 1
        self.rx = self.rx >> 1 | bit << 7 if lsb else (self.rx << 1 | bit) & 255

    @staticmethod
    def _matches(value, arg):
        return ((value ^ arg) & (arg >> 8)) == 0

    def _target(self, dest):
        if dest >= len(self.words):
            self.fault = f"row {dest} outside image"
            return False
        self.pc = dest
        return True

    def _ordinary(self, w, peer):
        key, arg = w >> 44 & 7, w >> 28 & 65535
        op, imm = w >> 8 & 15, w & 255
        condition = (True, self._matches(self.prev << 4 | self.sync, arg),
                     self.age >= arg, bool(self.tx_fifo), len(self.rx_fifo) < 8,
                     self._matches(self.rx, arg), bool(self.count),
                     self.captured if arg & 2 else self.equal if arg & 1 else peer)[key]
        if bool(condition) == bool(w & (1 << 47)):
            miss = w >> 48 & 255
            parked = miss == self.pc
            self.age = min(65535, self.age + 1) if parked and key == 2 else 0
            self._target(miss)
            return ("wait", False) if parked else ("miss", True)

        self.age = 0
        if op == 8:
            self.done = True
            return "halt", True
        if op == 1 and not self.tx_fifo:
            self.fault = "TX FIFO empty"
        if op == 2 and len(self.rx_fifo) == 8:
            self.fault = "RX FIFO full"
        dest = (w >> 56) | (self.rx & imm if op == 7 else 0)
        if self.fault or not self._target(dest):
            return "fault", False

        for pin in range(4):
            mode = w >> (20 + 2 * pin) & 3
            if mode:
                self._pin(pin, mode == 2, mode != 3)
        send, sample = w >> 16 & 3, w >> 12 & 3
        if send:
            self._shift(w >> 18 & 3, send == 2, send == 3)
        if sample == 3:
            self.rx = 0
        elif sample:
            self._sample(w >> 14 & 3, sample == 2)

        # Dispatch uses the old RX byte. The ALU and FIFO see this row's sample.
        r = imm & 3
        if op == 1:
            self.tx = self.tx_fifo.popleft()
        elif op == 2:
            self.rx_fifo.append(self.rx)
            self.rx = 0
        elif op == 3:
            self.tx = imm
        elif op == 4:
            self.tx = self.rx
        elif op == 5:
            self.count = imm
        elif op == 6:
            self.count = (self.count - 1) & 255
        elif op == 9:
            self.mark = imm & 1
        elif op == 10:
            self.regs[r] = self.rx
        elif op == 11:
            self.tx = self.regs[r]
        elif op == 12:
            self.regs[r] ^= self.rx
        elif op == 13:
            self.regs[r] = (self.regs[r] + self.rx) & 255
        elif op == 14:
            self.equal = int(self.regs[r] == self.rx)
        return AUX[op] if op else "hit", True

    def _measure(self):
        if not self.armed:
            return
        bit, level, minimum = self.capture
        active = (self.sync >> bit & 1) == level
        if not self.measuring:
            if active and (self.prev ^ self.sync) & (1 << bit):
                self.measuring, self.width = True, 1
        elif not active:
            self.measuring = False
            if self.width >= minimum:
                self.captured, self.armed = True, False
            else:
                self.width = 0
        elif self.width == 65535:
            self.overflow = True
        else:
            self.width += 1

    def _transfer(self, w, kind):
        pin, out, inp = w >> 19 & 3, w >> 17 & 3, w >> 15 & 3
        idle, phase = w >> 14 & 1, w >> 13 & 1
        lsb, clock, tx, rx = (bool(w & mask) for mask in (128, 64, 32, 16))
        first, second = w >> 36 & 4095, w >> 24 & 4095
        offset = w >> 48 & 15
        edge, stretch, pulse, level = kind == 1, kind == 2, kind == 4, kind == 6
        issue = not self.busy
        if issue:
            cs, select = w >> 53 & 3, kind == 0 and w >> 55 & 1
            if (((clock or edge or stretch or pulse) and tx and pin == out)
                    or (select and ((clock and cs == pin) or (tx and cs == out)))
                    or (kind == 0 and offset and (not rx or phase or offset > second))
                    or (edge and (clock or (w >> 52 & 1 and (phase or not rx))))
                    or (stretch and (idle or not phase or not clock or (tx and not w & 1)))
                    or (pulse and (tx or rx or not clock or first >= second
                                   or w >> 48 & 255 >= second))
                    or (level and (clock or tx or rx))):
                self.fault = "malformed transfer"
                return "fault", False
            self.busy = True
            self.elapsed = self.index = self.second = self.pending = self.stretched = 0
            if select:
                self._pin(cs, 0)
            if edge:
                self._pin(pin, 0, False)

        observed = self.sync >> pin & 1
        blocked = (stretch and self.second and not observed) or (level and observed != idle)
        limit = second if self.second else first
        if pulse and not self.second and self.tx & (1 if lsb else 128):
            limit = w >> 48 & 255
        if edge:
            advance = (not issue and (self.prev ^ self.sync) >> pin & 1
                       and observed == (idle if self.second else 1 - idle))
        else:
            advance = not issue and not blocked and self.elapsed == limit
        last = self.index == (w >> 21 & 7)
        finish = advance and (level or (last and (self.second or (edge and w >> 52 & 1))))
        send = tx and ((issue or self.stretched) if stretch else
                       ((issue and not phase) or (advance and self.second != phase and not finish)))
        now = advance and rx and self.second == phase
        delayed = kind == 0 and offset
        sample = (now and not delayed) or self.pending == 1

        if clock and (issue or advance):
            value = (issue or (self.second and not finish)) if pulse else (
                0 if stretch else idle if issue or self.second else 1 - idle)
            self._pin(pin, value, not stretch or issue or self.second)
        if sample:
            self._sample(inp, lsb)
        if send or (pulse and advance and self.second):
            self._shift(out, lsb, w & 1, send)
        if finish:
            if tx and kind and w >> 53 & 1:
                self._pin(out, 0, False)
            self.busy = False
            self.pc = w >> 56
            return "finish", True
        if issue:
            return "issue", False
        self.stretched = stretch and advance and self.second
        self.pending = offset if now and delayed else max(0, self.pending - 1)
        if blocked or (advance and (not pulse or self.second)):
            self.elapsed = 0
        elif not edge:
            self.elapsed += 1
        if advance:
            self.index += self.second
            self.second ^= 1
        return ("sample" if sample else "shift" if send else "edge" if advance else "hold"), False

    def _packet(self, w):
        op, addr = w >> 4 & 15, w >> 13 & 2047
        length = w >> 24 & 2047
        if op in (5, 6, 11) or op > 11 or (op == 10 and w & 1):
            raise ValueError(f"row {self.pc}: {mnemonic(w)} needs the RTL packet engine")
        self.drive = self.oe = 0
        self.packet_tick += 1
        tick = self.packet_tick
        if tick == 1:
            self.offset = self.result = 0
            self.length = (1 if w & 1 else 4) if op == 7 else 1 if op == 8 else length
            return "issue", False
        if op <= 4:  # Link and CRC configuration, no wire traffic.
            complete = tick == 3
        elif tick < 4:
            if addr < 8 * len(self.words) or not self.length or addr + self.length > 2048:
                self.fault = "invalid packet buffer"
            complete = False
        elif self.offset == self.length:
            complete = True
        else:
            complete = False
            index = addr + self.offset
            if op == 7:
                self.memory[index] = self.tx if w & 1 else w >> (24 + self.offset * 8) & 255
                self.offset += 1
            elif op == 9 and self.tx_fifo:
                self.memory[index] = self.tx_fifo.popleft()
                self.offset += 1
            elif op in (8, 10) and tick >= 6:
                if op == 8:
                    self.result = self.memory[index]
                    self.offset += 1
                elif len(self.rx_fifo) < 8:
                    self.rx_fifo.append(self.memory[index])
                    self.offset += 1
                    self.packet_tick = 3  # prefetch the next byte
        if not complete:
            return "memory", False
        self.packet_tick = 0
        self.rx = self.result
        self.pc = w >> 56
        return "finish", True

    def _execute(self, w, peer):
        if (w >> 8 & 15) != 15:
            return self._ordinary(w, peer)
        if w >> 56 >= len(self.words):
            self.fault = "invalid descriptor target"
            return "fault", False
        if not w & 4096:
            self.remaining = w >> 32 & 65535
            self.abort = w >> 16 & 65535
            self.abort_pc, self.timeout_pc = w >> 48 & 255, w & 255
            self.pc, self.cause = w >> 56, 0
            return "watch", True
        kind = w >> 1 & 7
        if kind == 7:
            return self._packet(w)
        if kind == 3:
            self.capture = w >> 19 & 3, w >> 14 & 1, w >> 32 & 65535
            self.armed, self.measuring = True, False
            self.captured = self.overflow = False
            self.width, self.pc = 0, w >> 56
            return "capture", True
        if kind == 5:
            if not self.captured or self.armed:
                self.fault = "capture not ready"
            else:
                self.rx = self.width >> (8 if w & 1 else 0) & 255
                self.pc = w >> 56
            return "read_capture", True
        return self._transfer(w, kind)

    def step(self, pins=None, *, peer=False):
        """Apply raw inputs for one clock. Row logic sees pins two clocks later."""
        if not self.running:
            raise RuntimeError("channel stopped")
        if pins is not None:
            self.raw = check(pins, 4)
        row, seen = self.pc, self.sync
        w = self.words[row]
        abort = self.abort >> 8 and self._matches(self.prev << 4 | seen, self.abort)
        if abort or self.remaining == 1:
            self.cause = 1 if abort else 2
            self._target(self.abort_pc if abort else self.timeout_pc)
            self._release()
            event, retired = ("abort" if abort else "timeout"), False
        else:
            self.remaining = max(0, self.remaining - 1)
            event, retired = self._execute(w, peer)
            if self.running and event != "capture":
                self._measure()
        if not self.running:
            self._release()
            if self.fault:
                event, retired = "fault", False
        self.prev, self.sync, self.meta = seen, self.meta, self.raw
        self.cycle += 1
        return Sample(self.cycle, self.raw, seen, row, self.pc, event, retired,
                      self.drive, self.oe, self.rx, self.tx, tuple(self.regs), self.count,
                      self.age, self.equal, self.mark, self.remaining, self.cause, self.busy,
                      len(self.tx_fifo), len(self.rx_fifo), self.width, self.captured,
                      self.done, self.fault)


if __name__ == "__main__":
    from tools.debugger import main
    main()
