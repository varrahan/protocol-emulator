# SPDX-License-Identifier: Apache-2.0
"""Blocking host port for CPython and MicroPython. Construct after chip reset."""
try:
    from time import sleep_us
except ImportError:
    from time import sleep

    def sleep_us(us):
        sleep(us / 1_000_000)


RX_VALID = 1
TX_READY = 2
DONE = 4
FAULT = 8
FIFO_DEPTH = 8
PIN_ABORT = 1
TIMEOUT = 2


class Emulator:
    def __init__(self, write_bus, read_bus, delay=sleep_us, polls=1000):
        self.write = write_bus
        self.read = read_bus
        self.delay = delay
        self.polls = polls
        self.req = 0

    def command(self, code, data=0):
        if self.req is None:
            raise RuntimeError("Reset the chip and recreate the driver after timeout")
        if not 0 <= code <= 7 or not 0 <= data <= 15:
            raise ValueError("Invalid command or nibble")
        payload = (code << 4) | data
        self.write(self.req | payload)
        self.delay(1)  # Allow the data and command pins to settle before REQ.
        self.req ^= 128
        self.write(self.req | payload)
        for _ in range(self.polls):
            self.delay(1)
            if (self.read() & 128) == self.req:
                # ACK and reply share an edge. Sample the settled reply again.
                self.delay(1)
                response = self.read()
                if response & 64:
                    raise RuntimeError("Command rejected", code, data)
                return response & 15
        self.req = None
        raise RuntimeError("Host ACK timeout")

    def status(self, channel):
        if channel not in (0, 1):
            raise ValueError("Channel must be 0 or 1")
        return self.command(0, channel)

    def load(self, channel, image):
        if not isinstance(image, (bytes, bytearray)) or not 8 <= len(image) <= 2048 or len(image) % 8:
            raise ValueError("Expected 1..256 complete big-endian rows")
        needed = 1
        for i in range(6, len(image), 8):
            if image[i] & 31 == 31:
                needed = max(needed, 4 if image[i+1] & 14 == 14 else 3)
        if needed > 1 and self.revision() < needed:
            raise RuntimeError("This program needs protocol engine revision %d" % needed)
        self.status(channel)
        self.command(1, 0)
        for byte in image:
            self.command(2, byte >> 4)
            self.command(2, byte & 15)
        last = self.command(7, 9) | (self.command(7, 10) << 4)
        if last + 1 != len(image) // 8 or not self.command(7, 11) & 8:
            raise RuntimeError("Program length or readiness mismatch")

    def revision(self):
        return self.command(7, 15)

    def _select_wake(self, channel):
        if channel not in (0, 1):
            raise ValueError("Channel must be 0 or 1")
        if self.revision() < 6:
            raise RuntimeError("Wake masks need protocol engine revision 6")
        self.status(channel)

    def wake_mask(self, channel):
        """Read extra wake pins, excluding automatic rule and WATCH inputs."""
        self._select_wake(channel)
        return self.command(0, 2)

    def set_wake_mask(self, channel, mask):
        """After loading, enable extra local P3..P0 wake pins on a stopped lane."""
        if not isinstance(mask, int) or not 0 <= mask <= 15:
            raise ValueError("Expected a four-bit wake mask")
        self._select_wake(channel)
        self.command(0, 4 | (mask & 3))
        self.command(0, 8 | (mask >> 2))
        if self.command(0, 2) != mask:
            raise RuntimeError("Wake mask readback mismatch")

    def fifo_routes(self):
        """Bit i routes RX on channel i to TX on the other channel."""
        if self.revision() < 5:
            raise RuntimeError("FIFO routing needs protocol engine revision 5")
        return self.command(1, 15)

    def set_fifo_route(self, source, enabled=True):
        """Change one direction while both channels are stopped, after loading."""
        if source not in (0, 1):
            raise ValueError("Channel must be 0 or 1")
        if self.revision() < 5:
            raise RuntimeError("FIFO routing needs protocol engine revision 5")
        self.status(source)
        self.command(1, 13 if enabled else 14)

    def packet_status(self, channel):
        """Return error code, received size and busy flag. Read at a stable program boundary."""
        self.status(channel)
        code = self.command(1, 9)
        n = self.command(1, 10) | (self.command(1, 11) << 4)
        hi = self.command(1, 12)
        return code, n | ((hi & 7) << 8), bool(hi & 8)

    def send_bytes(self, channel, data):
        """Pump a program's fill_packet. A timeout leaves the prefix queued."""
        for byte in data:
            for _ in range(self.polls):
                if self.send(channel, byte):
                    break
                if self.status(channel) & (DONE | FAULT):
                    raise RuntimeError("Engine stopped during fill")
            else:
                raise RuntimeError("TX FIFO stalled")

    def receive_bytes(self, channel, count):
        """Read a packet that a program explicitly publishes with drain_packet."""
        result = bytearray()
        for _ in range(count):
            for _ in range(self.polls):
                byte = self.receive(channel)
                if byte is not None:
                    result.append(byte)
                    break
                if self.status(channel) & FAULT:
                    raise RuntimeError("Engine fault during drain")
            else:
                raise RuntimeError("RX FIFO stalled")
        return bytes(result)

    def pulse_width(self, channel):
        """Return (cycles, saturated) or None. Read before rearming the capture."""
        self.status(channel)
        state = self.command(1, 4)
        if not state & 4:
            return None
        width = sum(self.command(1, 5+i) << (4*i) for i in range(4))
        return width, bool(state & 8)

    def queue_levels(self, channel):
        """Return TX and RX occupancy. Each reading is a separate snapshot."""
        self.status(channel)
        return self.command(7, 12), self.command(7, 13)

    def event_status(self, channel):
        """Return (last cause, armed, equal) from one debug snapshot."""
        self.status(channel)
        flags = self.command(7, 14)
        return flags & 3, bool(flags & 4), bool(flags & 8)

    def start(self, channel):
        self.status(channel)
        self.command(1, 1)

    def start_both(self):
        self.command(1, 3)

    def stop(self, channel):
        self.status(channel)
        self.command(1, 2)

    def send(self, channel, byte):
        """Queue one byte. Return False if the TX FIFO is full."""
        if not 0 <= byte <= 255:
            raise ValueError("Expected one byte")
        if not self.status(channel) & TX_READY:
            return False
        self.command(3, byte & 15)
        self.command(4, byte >> 4)
        return True

    def receive(self, channel):
        """Read the oldest received byte, or return None if the RX FIFO is empty."""
        if self.status(channel) & RX_VALID:
            return self.command(5) | (self.command(6) << 4)
        return None


def from_board(tt):
    """Connect to an already selected, clocked Tiny Tapeout project."""
    def write(value):
        tt.ui_in = value

    tt.uio_oe_pico = 0
    tt.reset_project(True)
    write(0)
    sleep_us(10)
    tt.reset_project(False)
    sleep_us(10)
    return Emulator(write, lambda: int(tt.uo_out))
