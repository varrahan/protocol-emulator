# SPDX-License-Identifier: Apache-2.0
"""Build the standalone RTL lab, or serve it with a local sensor editor."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.debugger import Image
from tools.simulator import Simulator

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/protocol-lab.html"
CAPTURES = ROOT / "test/output/lab"
FAULTS = ("ok", "retry", "nack", "recover", "bad_id", "scl_low", "sda_low")
START = '<script id="captures" type="application/json">'
END = '</script>'


def collect(directory):
    keys = [f"sensor-{n}-{out}-{fault}" for n in (1, 2)
            for out in ("spi", "wire") for fault in FAULTS]
    keys += [f"uart-{baud}-{gap}" for baud in (500000, 1000000, 2000000) for gap in (0, 240)]
    keys += ["ether-ping", "ether-drop", "ether-fcs", "usb-ack", "usb-lost"]
    programs, runs = {}, {}
    for key in keys:
        run = json.loads((directory / (key + ".json")).read_text())
        for name, program in run.pop("programs").items():
            if programs.setdefault(name, program) != program:
                raise ValueError(f"mismatched images for {name}")
        streams = run["streams"]
        assert len(streams) == 2 + len(run["pins"])
        for i, stream in enumerate(streams):
            edges, levels = stream[::2], stream[1::2]
            assert edges[0] == 0 and edges == sorted(set(edges)) and edges[-1] < run["ticks"]
            limit = len(programs[run["lanes"][i]]["rows"]) if i < len(run["lanes"]) else 2
            assert len(edges) == len(levels) and all(0 <= v < limit for v in levels)
        runs[key] = run
    return dict(programs=programs, runs=runs)


def build():
    data = collect(CAPTURES)
    head, body = PAGE.read_text().split(START)
    _, tail = body.split(END, 1)
    # Keep protocol source (including strings and comments) inert in HTML.
    encoded = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    PAGE.write_text(head + START + "\n" + encoded + "\n" + END + tail)
    print(f"Embedded {len(data['runs'])} RTL traces in {PAGE.name}")


def simulate(source, case):
    """The editor deliberately runs one channel, with the same strict peer as RTL."""
    from tools.sensor_model import Sensor
    if case not in FAULTS or not isinstance(source, str):
        raise ValueError("Choose a sensor case and provide .pe source.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "edited.pe"
        path.write_text(source)
        image = Image(path)
    if image.hz != 60_000_000:
        raise ValueError("Use the lab's 60 MHz clock.")
    peer = Sensor(case)
    model = Simulator(image.data, pins=peer.old)
    streams = [[], [0, 0], [], [], []]
    marks = [[0, "Start"]]
    deadline = None
    for tick in range(50000):
        count = peer.attempts
        try:
            pins = peer.resolve(model.oe, model.drive)
        except AssertionError as error:
            if deadline is not None:
                raise ValueError(f"Sensor rejected the bus at clock {tick} after the watchdog "
                                 f"expired at clock {deadline}. A short deadline can interrupt "
                                 "a byte before STOP. Try 180us or test with SCL stuck low.") from error
            raise ValueError(f"Sensor rejected the bus at clock {tick}. Check open-drain "
                             "pins, address 0x50, register 1 and ACK timing.") from error
        if count != peer.attempts:
            marks.append([tick, f"Address {peer.attempts}"])
        if model.step(pins).event == "timeout":
            deadline = tick
            marks.append([tick, "Deadline"])
        for events, value in zip(streams, (model.pc, 0, pins & 1, pins >> 1, int(bool(model.rx_fifo)))):
            if not events or events[-1] != value:
                events.extend((tick, value))
        if not model.running:
            break
    if model.fault or model.running:
        raise ValueError(model.fault or "Program still running after 50,000 clocks.")
    if model.rx_fifo:
        marks.append([tick, "Result"])
    return dict(ticks=tick+1, lanes=["edited"], streams=streams, marks=marks,
                pins=["SCL", "SDA", "RX valid"], detail="Channel 0 only · RX FIFO",
                result=" ".join(f"{v:02X}" for v in model.rx_fifo) or "Empty",
                program=dict(file="edited.pe", source=source,
                             rows=[row[:2] for row in image.listing]))


class Lab(BaseHTTPRequestHandler):
    def reply(self, data, mime, code=200):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != "/":
            return self.send_error(404)
        self.reply(PAGE.read_bytes().replace(b'data-editor="off"', b'data-editor="on"'), "text/html")

    def do_POST(self):
        # Only the local lab page can invoke pec. No file paths or flags from the client.
        host = f"127.0.0.1:{self.server.server_port}"
        if (self.path != "/simulate" or self.headers.get("Host") != host or
                self.headers.get("Origin") != "http://" + host or
                self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 32768:
                return self.send_error(413)
            request = json.loads(self.rfile.read(length))
            job = subprocess.run([sys.executable, "-m", "tools.lab", "worker"], cwd=ROOT,
                                 input=json.dumps(request), capture_output=True, text=True, timeout=5)
            if job.returncode:
                raise ValueError("Could not run this program.")
            self.reply(job.stdout.encode(), "application/json")
        except (ValueError, subprocess.TimeoutExpired) as error:
            self.reply(json.dumps(dict(error=str(error))).encode(), "application/json", 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "serve", "worker"])
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    if args.action == "build":
        build()
    elif args.action == "worker":
        # Bound compiler and simulation resources even for malformed edits.
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
        resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
        try:
            data = json.load(sys.stdin)
            print(json.dumps(simulate(data["source"], data["case"])))
        except (ValueError, KeyError, TypeError, IndexError, AssertionError) as error:
            print(json.dumps(dict(error=str(error)[:1500] or "Invalid program.")))
    else:
        with HTTPServer(("127.0.0.1", args.port), Lab) as http:
            print(f"Open http://127.0.0.1:{http.server_port}/", flush=True)
            try:
                http.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
