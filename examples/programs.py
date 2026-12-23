"""Programs for a 60 MHz system clock. Pin strings are P3, P2, P1, P0."""

from functools import partial
from examples.packets import packet_tx, packet_rx, ether_echo, usb_button, usb_reply, sni_match, sni_reply
from tools.assembler import Program, pattern

CLOCK = 60_000_000


def uart_tx(baud=115200):
    """8N1, idle high on P0. Consume host bytes until stopped."""
    bit = round(CLOCK / baud)
    p = Program()
    p.emit(pins="---1")
    p.label("idle")
    p.emit("tx", pins="---0", op="pull")
    if 4 <= bit <= 8192:
        # Account for the issue clock before the leading TX phase.
        p.emit("after", bit//2 - 1)
        p.transfer(bit-bit//2, bit//2, tx=0, lsb=True, mode=1)
        p.emit("after", bit-bit//2, pins="---1")
        p.emit("after", bit, hit="idle")
        return p
    for _ in range(8):
        p.emit("after", bit, send=("lsb", 0))
    p.emit("after", bit, pins="---1")
    p.emit("after", bit, hit="idle")
    return p


def uart_rx(baud=115200):
    """8N1 on P0. Reject false starts and halt on a bad stop bit."""
    bit = round(CLOCK / baud)
    p = Program()
    p.label("idle")
    p.emit("pins", pattern("---0", "---1"), sample=("clear", 0))
    # Confirm the start bit at its midpoint. Keep the data sampling phase.
    mid = bit // 2
    if mid > 1:
        p.emit("after", mid - 1)
    if mid:
        p.emit("pins", pattern("---0"), miss="idle")
    if 4 <= bit <= 8192:
        p.emit("after", bit - mid - 1)
        p.transfer(mid, bit - mid, rx=0, lsb=True)
        p.emit("after", mid - 1)
    else:
        for _ in range(8):
            p.emit("after", bit, sample=("lsb", 0))
        p.emit("after", bit-1)
    p.emit("pins", pattern("---1"), hit="idle", miss="framing_error", op="push")
    p.label("framing_error")
    p.emit(op="halt")
    return p


def ps2_rx():
    """Receive PS/2 device frames on P0 clock and P1 data, both inputs."""
    p = Program()
    falling = pattern("---0", "---1")
    p.label("idle")
    p.watch()  # Disarm the previous frame's deadline while waiting for START.
    p.emit("pins", pattern("--00", "---1"), sample=("clear", 0), op="set_count", imm=8)
    p.watch(timeout=65535, on_timeout="idle", hit="bit0")

    # The active branch tracks parity. Each LSB-first sample enters RX bit 7.
    for parity in (0, 1):
        p.label(f"bit{parity}")
        p.emit("pins", falling, sample=("lsb", 1), op="dec")
        p.emit("byte", 0x8080, hit=f"next{1-parity}", miss=f"next{parity}")
        p.label(f"next{parity}")
        p.emit("count", hit=f"bit{parity}", miss=f"parity{parity}")
        p.label(f"parity{parity}")
        p.emit("pins", falling)
        p.emit("pins", pattern(f"--{1-parity}-"), hit="stop", miss="discard")

    # Consume the stop edge even on a parity error. Publish only valid frames.
    p.label("discard")
    p.emit("pins", falling, hit="idle")
    p.label("stop")
    p.emit("pins", falling)
    p.emit("pins", pattern("--1-"), op="push", hit="idle", miss="idle")
    return p


def spi_controller(mode=0, half=6, read_reply=False, sample_delay=0):
    """Full duplex, MSB first. P0 SCK, P1 MOSI, P2 MISO, P3 active-low CS."""
    if mode not in range(4) or not 4 <= half <= 65536:
        raise ValueError("expected SPI mode 0..3 and half period 4..65536")
    cpol, cpha = divmod(mode, 2)
    if not 0 <= sample_delay < half or (sample_delay and (cpha or not read_reply)):
        raise ValueError("sample delay requires a CPHA=0 query and must fit the high or low half-cycle")
    idle, active = str(cpol), str(1-cpol)
    p = Program()
    p.emit(pins="1z0" + idle)
    p.label("ready")
    p.emit("tx", op="pull")
    if half <= 4096 and sample_delay < 16:
        p.transfer(half, half, clock=0, tx=1, rx=2, mode=mode, select=3)
        if read_reply:
            p.transfer(half, half, clock=0, tx=1, rx=2, mode=mode, sample_delay=sample_delay)
        p.emit("after", half, pins="1---", op="push", hit="ready")
        return p
    # Long phase lengths and large sample offsets use ordinary timed rows.
    p.emit(pins="0---", send=("none" if cpha else "msb", 1))
    # For a command/reply transaction, keep CS asserted for eight more
    # clocks. TX shifts in zeros and RX retains just the most recent byte.
    bits = 16 if read_reply else 8
    for i in range(bits):
        if cpha:
            p.emit("after", half, pins="---" + active, send=("msb", 1))
            p.emit("after", half, pins="---" + idle, sample=("msb", 2))
        elif sample_delay and i >= 8:
            # Account for the two synchronizer stages without moving SCK.
            p.emit("after", half, pins="---" + active)
            p.emit("after", sample_delay, sample=("msb", 2))
            p.emit("after", half-sample_delay, pins="---" + idle,
                   send=("msb" if i != bits-1 else "none", 1))
        else:
            p.emit("after", half, pins="---" + active, sample=("msb", 2))
            p.emit("after", half, pins="---" + idle,
                   send=("msb" if i != bits-1 else "none", 1))
    p.emit("after", half, pins="1---", op="push", hit="ready")
    return p


def bridge_spi_tx():
    """Write one byte per CS assertion without accumulating unused MISO bytes."""
    p = Program()
    p.emit(pins="1z00")
    p.label("ready")
    p.emit("tx", op="pull")
    p.transfer(6, 6, clock=0, tx=1, select=3)
    p.emit("after", 6, pins="1---", hit="ready")
    return p


def _spi_target():
    """Collect a command while watching deselect and a 1 ms frame deadline."""
    p = Program()
    p.label("release")
    p.emit(pins="zzzz", sample=("clear", 0))
    p.emit("pins", pattern("0--0"))
    p.watch(abort=pattern("1---"), on_abort="release",
            timeout=CLOCK // 1000, on_timeout="deselect")
    p.transfer(source="edge", clock=0, rx=1, finish_on_sample=True)
    return p


def _spi_reply(p):
    p.label("reply")
    # Wait for falling edges to launch and rising edges to complete.
    p.transfer(source="edge", mode=3, clock=0, tx=2)
    p.label("deselect")
    p.emit("pins", pattern("1---"), hit="release")
    return p


def spi_responder():
    """Mode 0 target. A0..A3 select four responses, with FF as default."""
    p = _spi_target()
    p.emit("byte", 0xFCA0, op="dispatch", imm=3, hit="table", miss="unknown")
    p.label("unknown")
    p.emit(op="load", imm=0xFF, hit="reply")
    while len(p.rows) % 4:
        p.emit(op="halt")
    p.label("table")
    for byte in (0x3C, 0xA5, 0xC3, 0x5A):
        p.emit(op="load", imm=byte, hit="reply")
    return _spi_reply(p)


def spi_accumulator():
    """Reply with the running sum of command bytes, modulo 256."""
    p = _spi_target()
    p.emit(op="add", imm=0)
    p.emit(op="restore", imm=0)
    return _spi_reply(p)


def i2c_write(address=0x50, rate=400000):
    """Single-controller write. P0 SCL, P1 SDA. Both pins require pull-ups.

    One TX byte per START. RX reports 0 for ACK on address and data, or 1
    for NACK in either phase. Wait for the observed SCL high after release.
    """
    if rate not in (100000, 400000) or not 0 <= address <= 0x7F:
        raise ValueError("expected a 7-bit address and 100 or 400 kHz")
    low, high = (300, 300) if rate == 100000 else (84, 66)
    p = Program()
    p.label("idle")
    p.emit("tx", op="load", imm=address << 1)
    p.emit("pins", pattern("--11"), pins="--0z")  # START
    p.emit("after", high, pins="---0")

    for phase in ("address", "data"):
        # Wait for actual SCL high on every bit. Two clocks for input sync.
        p.transfer(low, high-2, source="stretch", clock=0, tx=1,
                   mode=1, open_drain=True)
        p.emit("after", 3, pins="--z-")
        p.transfer(low-4, high-2, bits=1, source="stretch", clock=0, rx=1, mode=1)
        if phase == "address":
            p.emit("byte", 0x0100, op="pull", hit="data", miss="nack")
            p.label("nack")
            p.emit(op="pull", hit="stop")  # discard rejected TX byte
            p.label("data")
    p.label("stop")
    p.emit("after", 3, pins="--0-")
    p.emit("after", low-3, pins="---z")
    p.emit("pins", pattern("---1"))
    p.emit("after", high, pins="--zz", op="push")  # STOP
    # Count bus-free time only once the pull-up has brought SDA high.
    p.wait_level(1, 1, clocks=low, hit="idle")
    return p


def pulse_meter():
    """Report a high pulse on P0 in clocks, low byte first. Ignore runt pulses."""
    p = Program()
    p.capture(0, minimum=3)
    p.emit("captured")
    p.read_capture()
    p.emit(op="push")
    p.read_capture(high_byte=True)
    p.emit(op="push")
    p.emit(op="halt")
    return p


def pulse_tx():
    """Fixed 75-clock bit cells, 21 or 42 clocks high, MSB first on P0."""
    p = Program()
    p.emit(pins="---0")
    p.label("ready")
    p.emit("tx", op="pull")
    p.pulses(0, 75, 21, 42, hit="ready")
    return p


EXAMPLES = {
    "usb_button": usb_button,
    "usb_nak": usb_reply,
    "sni_match": sni_match,
    "sni_reply": sni_reply,
    "sni_tx": packet_tx,
    "sni_rx": packet_rx,
    "ether_echo": ether_echo,
    "manchester_tx": partial(packet_tx, mode="ethernet"),
    "manchester_rx": partial(packet_rx, mode="ethernet"),
    "pulse_meter": pulse_meter,
    "pulse_tx": pulse_tx,
    "uart_tx": uart_tx,
    "uart_rx": uart_rx,
    "bridge_uart_rx": partial(uart_rx, baud=2_000_000),
    "bridge_spi_tx": bridge_spi_tx,
    "ps2_rx": ps2_rx,
    **{f"spi_mode{mode}": partial(spi_controller, mode) for mode in range(4)},
    "spi_query": partial(spi_controller, half=10, read_reply=True, sample_delay=2),
    "spi_responder": spi_responder,
    "spi_accumulator": spi_accumulator,
    "i2c_100k": partial(i2c_write, rate=100000),
    "i2c_400k": i2c_write,
}
