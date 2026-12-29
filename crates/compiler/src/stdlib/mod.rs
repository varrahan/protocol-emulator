// SPDX-License-Identifier: Apache-2.0
//! Whole-channel generators. Scheduled profiles bypass the loop optimizer,
//! whereas SPI targets expand to ordinary protocol statements.
use crate::{Buffer, Compilation, Report, Result, Site};
use std::collections::BTreeMap;
use std::fmt::Write;

#[derive(Default)]
pub(crate) struct Options<'a> {
    pub numbers: BTreeMap<&'a str, u64>,
    pub symbols: BTreeMap<&'a str, &'a str>,
}

impl<'a> Options<'a> {
    fn num(&mut self, name: &str, default: u64) -> u64 {
        self.numbers.remove(name).unwrap_or(default)
    }
    fn symbol(&mut self, name: &str, default: &'a str) -> &'a str {
        self.symbols.remove(name).unwrap_or(default)
    }
    fn buffer(&mut self) -> Native<usize> {
        let address = self.num("buffer", 512);
        if address >= pe_isa::SRAM_BYTES as u64 {
            return Err("buffer address outside SRAM".into());
        }
        Ok(address as usize)
    }
    fn finish(&self) -> Native<()> {
        if let Some(key) = self.numbers.keys().chain(self.symbols.keys()).next() {
            return Err(format!("unexpected option '{key}'"));
        }
        Ok(())
    }
}

type Native<T> = std::result::Result<T, String>;

#[derive(Default)]
struct Lane {
    text: String,
    lines: usize,
    pins: Vec<(String, u8)>,
    report: Report,
}

impl Lane {
    fn new(names: &[&str]) -> Self {
        let pins = names
            .iter()
            .enumerate()
            .map(|(i, name)| (name.to_string(), i as u8))
            .collect();
        Self {
            pins,
            ..Self::default()
        }
    }
    fn single(name: &str, pin: u8) -> Self {
        Self {
            pins: vec![(name.into(), pin)],
            ..Self::default()
        }
    }
    fn emit(&mut self, line: &str) {
        if !line.ends_with(':') {
            self.text.push_str("    ");
        }
        self.text.push_str(line);
        self.text.push('\n');
        self.lines += 1;
    }
    fn buffer(&mut self, name: &str, address: usize, size: usize) {
        self.report
            .buffers
            .push((name.to_string(), Buffer { address, size }));
    }
    fn literal(&mut self, address: usize, data: &[u8]) {
        for (i, chunk) in data.chunks(4).enumerate() {
            let mut word = [0u8; 4];
            word[..chunk.len()].copy_from_slice(chunk);
            writeln!(
                self.text,
                "    store_packet address={} data={:08x}",
                address + i * 4,
                u32::from_be_bytes(word)
            )
            .unwrap();
            self.lines += 1;
        }
    }
}

macro_rules! emit {
    ($lane:expr, $($line:literal),+ $(,)?) => {{
        $($lane.emit(&format!($line));)+
    }};
}

mod packets;
mod peripherals;
mod serial;
mod usb;
pub(crate) use serial::{bit_clocks, level, pulse_train, uart_data};

pub(crate) fn build(
    profile: &str,
    mut options: Options<'_>,
    hz: u64,
    optimize: bool,
    site: Site,
) -> Result<Compilation> {
    let error = |e: String| site.error(format!("{profile}: {e}"));
    if matches!(profile, "spi.responder" | "spi.accumulator") {
        let body = serial::target(profile, &mut options).map_err(error)?;
        options.finish().map_err(error)?;
        let source = format!("protocol Target {{ clock {hz}Hz; {body} }}");
        let mut result = crate::compile_source(&source, optimize).map_err(|e| error(e.message))?;
        result.source_lines.fill(site.line);
        return Ok(result);
    }
    if hz != 60_000_000
        && matches!(
            profile.split_once('.').map(|p| p.0),
            Some("i2c" | "usb" | "ethernet")
        )
    {
        return Err(site.error("this profile requires a 60 MHz clock"));
    }
    let o = &mut options;
    let mut lane = match profile {
        "uart.tx" | "uart.rx" => serial::uart(hz, profile == "uart.tx", o),
        "spi.controller" | "spi.query" => serial::controller(profile == "spi.query", o),
        "i2c.write" => serial::i2c(o),
        "i2c.read" => peripherals::read(o),
        "i2c.target" => peripherals::target(o),
        "can.tx" => peripherals::can(hz, o),
        "jtag.idcode" => peripherals::idcode(hz, o),
        "custom.pulse_tx" | "custom.pulse_meter" => {
            Ok(serial::pulse(profile == "custom.pulse_tx", o))
        }
        "custom.ps2_rx" => Ok(serial::ps2(o)),
        "custom.tx" | "custom.rx" => packets::raw(profile == "custom.tx", o),
        "ethernet.tx" | "ethernet.rx" | "ethernet.echo" | "ethernet.match" | "ethernet.reply" => {
            packets::ethernet(profile, o)
        }
        "usb.nak" => usb::nak(o),
        "usb.hid_button" => usb::hid(o),
        _ => return Err(site.error(format!("unknown library profile '{profile}'"))),
    }
    .map_err(error)?;
    options.finish().map_err(error)?;
    let program = pe_assembler::assemble(&lane.text).map_err(|e| error(e.message))?;
    lane.report.clock_hz = hz;
    lane.report.rows = program.words.len();
    Ok(Compilation {
        source_lines: vec![site.line; lane.report.rows],
        program,
        assembly: lane.text,
        report: lane.report,
        pins: lane.pins,
    })
}
