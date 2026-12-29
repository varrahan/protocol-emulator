# SPDX-License-Identifier: Apache-2.0
"""An open-drain target driven only by wire transitions, never the channel PC."""


class Sensor:
    def __init__(self, case, register=1, address=0x50):
        self.case = case
        self.register = register
        self.address = address
        self.stuck = {"recover": 4, "sda_low": 99}.get(case, 0)
        self.old = 1 if self.stuck else 2 if case == "scl_low" else 3
        self.phase = None
        self.attempts = self.stops = self.pulses = 0
        self.samples = []
        self.stretch = 37 if case == "stretch" else 0
        self.reply = 0x42
        self.pull_down = False

    def resolve(self, oe, out):
        assert not out & oe & 3 and not oe & 12, (out, oe)
        bus = ~oe & 3
        if self.case == "scl_low":
            bus &= ~1
        if self.stuck:
            if not self.old & 1 and bus & 1:
                self.pulses += 1
            if self.old & 1 and not bus & 1 and self.pulses:
                self.stuck -= 1
            if self.stuck:
                bus &= ~2
        if self.phase is not None and not self.old & 1:
            self.pull_down = False
            i = len(self.samples)
            if self.stretch and self.phase == "read" and i == 12 and bus & 1:
                self.stretch -= 1
                bus &= ~1
            if self.phase == "read" and 9 <= i < 17 and self.samples[8] == 0:
                assert not oe & 2, "controller drove SDA during read"
                if not (self.reply >> (16-i)) & 1:
                    self.pull_down = True
            elif i == 8 or (self.phase == "write" and i == 17):
                nack = (self.case == "nack" or
                        self.case == "retry" and self.attempts == 1 or
                        self.case == "register_nack" and i == 17 or
                        self.case == "read_nack" and self.phase == "read")
                if not nack:
                    self.pull_down = True
        if self.pull_down:
            bus &= ~2
        if self.old == 3 and bus == 1:
            if self.phase is None:
                self.phase = "write"
                self.attempts += 1
                self.reply = (0x27 if self.case == "bad_id" or
                              self.case == "retry_id" and self.attempts == 1 else 0x42)
            else:
                assert self.phase == "write" and len(self.samples) == 19
                assert self.samples[8] == self.samples[17] == 0
                self.phase = "read"
            self.samples = []
        elif self.old == 1 and bus == 3:
            self.stops += 1
            self.phase = None
        elif self.phase and not self.old & 1 and bus & 1:
            self.samples.append(bus >> 1)
            n = len(self.samples)
            if n in (9, 18):
                assert not oe & 2, "ACK/NACK must release SDA"
            if n in (8, 17):
                data = sum(b << (7-j) for j, b in enumerate(self.samples[-8:]))
                want = (self.address << 1 | int(self.phase == "read") if n == 8
                        else self.register if self.phase == "write" else self.reply)
                assert data == want, (self.phase, data, want, self.samples)
            if self.phase == "read" and n == 18:
                assert bus & 2, "missing final NACK"
        self.old = bus
        return bus


CASES = {
    "ok": (0x42, 1), "stretch": (0x42, 1), "retry": (0x42, 2),
    "retry_id": (0x42, 2), "bad_id": (0xe3, 2), "nack": (0xe1, 2),
    "register_nack": (0xe1, 2), "read_nack": (0xe1, 2), "recover": (0x42, 1),
    "scl_low": (0xe2, 0), "sda_low": (0xe2, 0),
}
