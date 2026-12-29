# SPDX-License-Identifier: Apache-2.0
"""Record a two-minute captioned walkthrough from the standalone trace lab."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/protocol-lab.html"
MOVIE = PAGE.with_suffix(".mp4")
FPS = 6

# Each shot is six seconds. Motion scrubs the recorded ticks in the active window.
# The last two numbers select the start and end fractions of that window.
SHOTS = [
    ("01   SENSOR", "What if a sensor ignores the first request?",
     "Two programs share the work. After START, the host stays out of the exchange.",
     "", 0, .22),
    ("01   SENSOR", "Start with a clean register read.",
     "Channel 0 writes register 1 at address 0x50. The sensor acknowledges the address.",
     "select('fault','ok');", 0, .48),
    ("01   SENSOR", "A repeated START switches the bus to read.",
     "The controller reads the ID, sends a final NACK and releases the bus.",
     "$('src').click();", .48, .98),
    ("01   SENSOR", "Channel 1 publishes 0x42 over SPI.",
     "The FIFO carries the result internally. Count the eight clock pulses in the blue trace.",
     "mark('Output');$('asm').click();", .08, .94),
    ("02   RECOVERY", "Reject the first address. Allow one attempt.",
     "The program stops after the NACK and reports error 0xE1. Pin this result as the baseline.",
     "select('attempts','1');select('fault','retry');select('lane','0');$('pin').click();", 0, .97),
    ("02   RECOVERY", "Change one digit in the behavior tree.",
     "Set the retry count to two. The offline lab loads the RTL recording for that program.",
     "$('edit').click();editor.value=editor.value.replace('retry 1 tick','retry 2 tick');"
     "editor.setSelectionRange(editor.value.indexOf('retry 2'),editor.value.indexOf('retry 2')+20);"
     "editor.scrollTop=editor.scrollHeight;", None, None),
    ("02   RECOVERY", "Same fault. A second attempt gets through.",
     "Dashed gold shows the failed run. The second address phase begins just as that run ends.",
     "$('run').click();$('ghost').click();", 0, .55),
    ("02   RECOVERY", "Two attempts produce just one output frame.",
     "The sensor returns the expected ID. Only the final byte reaches the SPI transmitter.",
     "$('ghost').click();mark('Output');", .1, .9),
    ("02   RECOVERY", "Now hold the data line low for four pulses.",
     "The controller clocks the stuck target until SDA rises, issues STOP and starts the read.",
     "select('fault','recover');mark('Acquire');", 0, .94),
    ("02   RECOVERY", "A stuck clock triggers the watchdog.",
     "Each attempt gets 180 µs. When both expire, the program releases its pins and reports 0xE2.",
     "select('fault','scl_low');$('fit').click();", 0, .998),
    ("02   RECOVERY", "Swap the output program. Keep the sensor code.",
     "The same 0xE2 now travels on one wire. After sync, a second pulse in a cell means one.",
     "select('output','wire');mark('Output');", 0, .97),
    ("03   ETHERNET", "Load a frame matcher and a responder.",
     "Channel 1 checks an incoming Ethernet frame carrying PING on a serial PHY interface.",
     "choose('ether');", 0, .44),
    ("03   ETHERNET", "A valid PING triggers PONG.",
     "Channel 0 enables its transmitter. The peer checks every bit of the outgoing frame.",
     "select('lane','0');", .44, .99),
    ("03   ETHERNET", "Flip one bit in the frame check sequence.",
     "The payload still says PING. The dashed baseline shows the reply that is now suppressed.",
     "select('frame','fcs');select('lane','1');$('ghost').click();", .34, .98),
    ("04   USB HID", "Poll a button, then release it.",
     "With an ACK for every report, the payload changes from 01 to 00 and the data toggle advances.",
     "choose('usb');select('ack','ack');", 0, .98),
    ("04   USB HID", "Drop the first ACK.",
     "The button is low by poll two. The device still repeats DATA0 with the original 01 report.",
     "select('ack','lost');", .15, .62),
    ("04   USB HID", "The next ACK lets the report advance.",
     "Poll three finally returns DATA1 with the released state. The independent host checks the waveform.",
     "", .62, .99),
    ("05   BRIDGE", "Feed three UART bytes into the FIFO.",
     "Channel 1 forwards each byte over SPI. The three select pulses delimit three output frames.",
     "choose('uart');", 0, .98),
    ("05   BRIDGE", "Halve the baud rate and add a gap.",
     "Gold shows the original timing. The outputs move apart, but the SPI clock stays at 5 MHz.",
     "select('rate','1000000');select('gap','240');$('ghost').click();select('lane','1');", 0, .95),
    ("06   INSPECT", "Follow a clock back to the program.",
     "Open protocol-lab.html to explore the traces. Run make lab to compile your own sensor edits.",
     "choose('sensor');select('output','spi');select('fault','retry');mark('Address 2');$('src').click();",
     .08, .94),
]

STYLE = """
main {padding:0 38px}
header {padding:10px 0}
nav button {padding:9px 0 7px}
.intro {margin:13px 0}
.intro p {max-width:770px}
.metrics {padding:9px 0;margin-bottom:11px}
.scope {gap:9px}
#code {height:185px}
textarea::selection {background:#ffd079;color:#102733}
footer {display:none}
dialog {margin-top:45px}
#caption {position:fixed;inset:auto 0 0 0;padding:19px 40px;height:124px;color:white;
  background:#0a1c26;font-family:Inter,sans-serif;display:flex;align-items:center;gap:28px;z-index:1}
#chapter {font:600 15px monospace;color:#5ce6c9;min-width:152px}
#caption b {display:block;font-size:28px;letter-spacing:-.6px;margin-bottom:5px}
#sub {font-size:18px;color:#c8dbe1}
#timeline {position:absolute;bottom:0;left:0;height:5px;background:#53d5ba}
#stamp {margin-left:auto;color:#a7bac3;font:16px monospace}
"""


def record(page, ffmpeg):
    page.goto(PAGE.as_uri())
    page.add_style_tag(content=STYLE)
    page.evaluate("""() => {
        window.select=(id,value)=>{$(id).value=value;$(id).dispatchEvent(new Event('change'))};
        window.mark=label=>[...$('marks').children].find(el=>el.textContent===label).click();
        document.body.insertAdjacentHTML("beforeend",'<aside id="caption"><span id="chapter"></span>'
          +'<div><b id="heading"></b><div id="sub"></div></div><div id="stamp"></div>'
          +'<div id="timeline"></div></aside>');
    }""")
    for shot, (chapter, title, subtitle, action, start, end) in enumerate(SHOTS):
        page.evaluate("()=>{" + action + "}")
        page.evaluate("""([chapter,title,sub])=>{
            $("chapter").textContent=chapter;$("heading").textContent=title;$("sub").textContent=sub;
            window.firstTick=left;window.windowSize=span;
        }""", [chapter, title, subtitle])
        page.wait_for_timeout(60)
        bounds = page.locator(".grid").bounding_box()
        assert bounds["y"] + bounds["height"] <= 686
        if start is None:
            # Place the caption above the modal backdrop.
            page.evaluate('()=>document.querySelector("dialog").append($("caption"))')
        for frame in range(6*FPS):
            pos = None if start is None else start+(end-start)*frame/(6*FPS-1)
            page.evaluate("""([pos,seconds])=>{
                if(pos!==null)seek(firstTick+windowSize*pos);
                $("timeline").style.width=(seconds/120*100)+"%";
                $("stamp").textContent=Math.floor(seconds/60)+":"+String(Math.floor(seconds)%60).padStart(2,"0");
            }""", [pos, shot*6+frame/FPS])
            ffmpeg.stdin.write(page.screenshot())
        if start is None:
            page.evaluate('()=>document.body.append($("caption"))')


def main():
    binary = shutil.which("ffmpeg")
    if not binary:
        from imageio_ffmpeg import get_ffmpeg_exe
        binary = get_ffmpeg_exe()
    with sync_playwright() as pl, tempfile.TemporaryDirectory(dir=MOVIE.parent) as temp:
        dest = Path(temp) / MOVIE.name
        with pl.chromium.launch() as browser:
            page = browser.new_page(viewport=dict(width=1440, height=810))
            with subprocess.Popen([binary, "-loglevel", "error", "-f", "image2pipe",
                                   "-framerate", str(FPS), "-vcodec", "png", "-i", "-",
                                   "-vf", "fps=24", "-vcodec", "libx264", "-crf", "16",
                                   "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dest)],
                                  stdin=subprocess.PIPE) as ffmpeg:
                record(page, ffmpeg)
                ffmpeg.stdin.close()
                if ffmpeg.wait():
                    raise SystemExit("Video export failed")
        dest.replace(MOVIE)


if __name__ == "__main__":
    main()
