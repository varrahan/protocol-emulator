# Protocol Emulator trace lab

[Download the standalone HTML](protocol-lab.html) or
[watch the two-minute captioned demonstration](protocol-lab.mp4).
Open the downloaded file in a browser. It has no external dependencies.
The file can also be served as a static page. A repository file viewer
may display its source instead of running it.

## Try the four experiments

| Experiment | Change | What to check |
|---|---|---|
| I²C sensor | Keep First NACK and change Attempts from 1 to 2 | One SPI frame carries E1 or 42. Channel 0 grows from 99 to 193 rows. |
| Ethernet | Switch valid PING to corrupt FCS, then to valid DROP | A bad check sequence or an unmatched payload keeps TX_EN low. |
| USB HID | Drop the first ACK | Poll two repeats DATA0 with 01 after the button goes low. Poll three delivers DATA1 with 00. |
| UART → SPI | Change 2 Mbaud to 1 Mbaud and add a 4 µs gap | All three bytes cross the FIFO in order. SPI stays at 5 MHz. |

Choose **Pin current** before changing a parameter. **Overlay baseline**
draws matching pins in dashed gold, aligned at clock zero. The overlay
ends with the pinned capture. The gold cursor reports one sample per
core clock. Use the slider, arrow keys or ±1 controls to inspect a clock.
The phase buttons zoom in. **Fit** restores the full capture.
Switch channels to inspect each program counter. **Source** and
**Assembly** follow the same row. One program row occupies eight bytes.
The bar measures program storage only. Packet buffers share that SRAM.

All 39 presets are digital RTL recordings at nominal 60 MHz. Capture
length includes the testbench's observation interval, which may include
idle clocks. It is not a latency benchmark. In particular, the Ethernet
bench waits for a response even on rejected frames. It uses a serial PHY
interface and a private EtherType, with no IP or ICMP stack. The USB
capture begins after configuration. The sensor model is described
[alongside the other protocols](peripherals.md).

## Compile a sensor edit

The offline editor recognizes the one- and two-attempt versions of
[sensor.pe](../examples/sensor.pe). For arbitrary sensor edits, run
`make lab` in the configured Ubuntu or WSL project and open
[the local editor](http://127.0.0.1:8787/). Select a sensor fault, choose
**Edit .pe**, change a deadline or retry count and choose **Compile &
simulate**. Select **SCL stuck low** and change `180us` to `90us`.
Each attempt now takes 5,400 fewer clocks. On a normal bus a deadline
shorter than the read can interrupt a byte without a STOP. The strict
peer may reject the next START. Releasing the local pins cannot force
another device to release the bus.

The loopback server invokes the local Rust compiler and runs channel 0
in the Python simulator against the same strict peer used by the RTL
bench. Keep the 60 MHz clock, open-drain pin assignments, address 0x50
and register 1. Edited runs display the RX FIFO directly. They stop at
HALT or report a fault, peer mismatch or 50,000-clock limit.
Select a preset to switch back to recorded RTL. Stop the server with
Ctrl+C. It does not write edits to the example files.

## Regenerate

Run `make lab-capture` after changing any of the example programs,
compiler or RTL. [The bench](../test/lab_checks.py) loads the images
through the ordinary host protocol, checks external waveforms and
samples the hardware PCs at falling clock edges. The PCs are only used
for display. [The builder](../tools/lab.py) validates the event streams
and embeds them with compiler debug records in the HTML. CI checks that
this process leaves the committed page unchanged.

To regenerate the silent video, install Python Playwright, Chromium and
FFmpeg in a separate environment. Run `python -m playwright install chromium`
and `python scripts/record_lab.py`. The script can use `imageio-ffmpeg`
when system FFmpeg is unavailable. It records the local page and burns
the captions into the video. No service or attached board is needed.
