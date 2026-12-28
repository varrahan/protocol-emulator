// SPDX-License-Identifier: Apache-2.0
//! Recursive descent into symbolic, source-located rows.
use crate::lexer::{identifier, tokens, Token};
use crate::optimizer::{Row, Schedule};
use crate::stdlib::{self, Options};
use crate::{Buffer, Compilation, Result, Site};
use std::collections::HashSet;

mod tree;

pub(crate) struct Parser<'a> {
    tokens: Vec<Token<'a>>,
    cursor: usize,
    optimize: bool,
    hz: u64,
    pins: Vec<(&'a str, &'a str, u8)>,
    schedule: Schedule,
    initialized: HashSet<usize>,
    received: bool,
    rx: Option<&'a str>,
    guard: Option<(Option<String>, bool)>,
    repeating: bool,
}

impl<'a> Parser<'a> {
    pub fn new(source: &'a str, optimize: bool) -> Self {
        Self {
            tokens: tokens(source),
            cursor: 0,
            optimize,
            hz: 0,
            pins: Vec::new(),
            schedule: Schedule::default(),
            initialized: HashSet::new(),
            received: false,
            rx: None,
            guard: None,
            repeating: false,
        }
    }

    fn site(&self) -> Site {
        self.tokens[self.cursor].site
    }
    fn peek(&self) -> &'a str {
        self.tokens[self.cursor].text
    }
    fn take(&mut self) -> Result<&'a str> {
        let s = self.peek();
        if s == "<end>" {
            return Err(self.site().error("unexpected end of protocol"));
        }
        self.cursor += 1;
        Ok(s)
    }
    fn accept(&mut self, s: &str) -> bool {
        if self.peek() != s {
            return false;
        }
        self.cursor += 1;
        true
    }
    fn expect(&mut self, s: &str) -> Result<()> {
        if !self.accept(s) {
            return Err(self
                .site()
                .error(format!("expected '{s}', got '{}'", self.peek())));
        }
        Ok(())
    }
    fn end(&mut self) -> Result<()> {
        self.expect("}")?;
        if self.peek() != "<end>" {
            return Err(self.site().error("unexpected text after protocol"));
        }
        Ok(())
    }
    fn name(&mut self) -> Result<&'a str> {
        if !identifier(self.peek()) {
            return Err(self.site().error("expected an identifier"));
        }
        self.take()
    }
    fn variable(&self, name: &str) -> bool {
        self.schedule.vars.iter().any(|(s, _)| s == name)
    }
    fn buffer(&self, name: &str) -> Option<Buffer> {
        self.schedule
            .buffers
            .iter()
            .find(|(s, _)| s == name)
            .map(|(_, b)| *b)
    }
    fn new_name(&mut self) -> Result<&'a str> {
        let site = self.site();
        let name = self.name()?;
        if self.pins.iter().any(|(s, _, _)| *s == name)
            || self.variable(name)
            || self.buffer(name).is_some()
            || self.rx == Some(name)
        {
            return Err(site.error(format!("duplicate name '{name}'")));
        }
        if matches!(
            name,
            "spi"
                | "if"
                | "else"
                | "let"
                | "match"
                | "wait"
                | "repeat"
                | "delay"
                | "buffer"
                | "budget"
                | "spi_clock"
                | "abort"
                | "timeout"
                | "loop"
                | "default"
                | "LOW"
                | "HIGH"
                | "Z"
        ) {
            return Err(site.error(format!("reserved name '{name}'")));
        }
        Ok(name)
    }
    fn number(&mut self) -> Result<u64> {
        let site = self.site();
        pe_assembler::integer(self.take()?).map_err(|e| site.error(e))
    }
    fn byte(&mut self) -> Result<u8> {
        let site = self.site();
        self.number()?
            .try_into()
            .map_err(|_| site.error("expected a value in 0..255"))
    }
    fn frequency(&mut self) -> Result<u64> {
        let n = self.number()?;
        let at = self.site();
        let scale = match self.take()? {
            "Hz" => 1,
            "kHz" => 1000,
            "MHz" => 1_000_000,
            _ => 0,
        };
        n.checked_mul(scale)
            .filter(|n| *n > 0)
            .ok_or_else(|| at.error("expected a positive clock rate in Hz, kHz or MHz"))
    }
    fn duration(&mut self, max: Option<u64>, zero: bool) -> Result<u64> {
        let at = self.site();
        let n = self.number()?;
        let ticks = if self.accept("cycles") {
            n
        } else {
            let unit = self.site();
            let divisor = match self.take()? {
                "s" => 1,
                "ms" => 1_000,
                "us" => 1_000_000,
                "ns" => 1_000_000_000,
                _ => return Err(unit.error("expected cycles, ns, us, ms or s")),
            };
            let product = n as u128 * self.hz as u128;
            if product % divisor != 0 {
                return Err(at.error(format!(
                    "duration is not a whole number of clocks at {} Hz",
                    self.hz
                )));
            }
            (product / divisor)
                .try_into()
                .map_err(|_| at.error("duration too large"))?
        };
        if let Some(limit) = max {
            if ticks == 0 || ticks > limit {
                return Err(at.error(format!("duration must be 1..{limit} clocks")));
            }
        } else if ticks == 0 && !zero {
            return Err(at.error("duration must be positive"));
        }
        Ok(ticks)
    }
    fn pin_number(&mut self) -> Result<u8> {
        let at = self.site();
        match self.take()?.as_bytes() {
            [b'P', p @ b'0'..=b'3'] => Ok(p - b'0'),
            _ => Err(at.error("expected a pin P0..P3")),
        }
    }
    fn declarations(&mut self) -> Result<()> {
        self.expect("clock")?;
        self.hz = self.frequency()?;
        self.expect(";")?;
        while matches!(
            self.peek(),
            "input" | "output" | "var" | "buffer" | "budget" | "spi_clock"
        ) {
            let at = self.site();
            let kind = self.take()?;
            match kind {
                "budget" => {
                    if self.schedule.budget.is_some() {
                        return Err(at.error("duplicate loop budget"));
                    }
                    self.schedule.budget = Some((self.duration(None, false)?, at));
                }
                "spi_clock" => {
                    if self.schedule.spi_clock.is_some() {
                        return Err(at.error("duplicate SPI clock"));
                    }
                    self.schedule.spi_clock = Some((self.frequency()?, at));
                }
                "buffer" => {
                    let name = self.new_name()?;
                    self.expect("[")?;
                    let size = self.number()?;
                    self.expect("]")?;
                    let end = self.schedule.free_end();
                    if size == 0 || size > end as u64 {
                        return Err(at.error("buffer size must fit the remaining channel SRAM"));
                    }
                    let size = size as usize;
                    self.schedule.buffers.push((
                        name.into(),
                        Buffer {
                            address: end - size,
                            size,
                        },
                    ));
                    self.schedule.buffer_origin = Some(at);
                }
                _ => {
                    let name = self.new_name()?;
                    self.expect("=")?;
                    if kind == "var" {
                        if self.number()? != 0 {
                            return Err(at.error("persistent byte variables start at zero"));
                        }
                        self.schedule.vars.push((name.into(), at));
                    } else {
                        let pin_site = self.site();
                        let pin = self.pin_number()?;
                        if self.pins.iter().any(|(_, _, p)| *p == pin) {
                            return Err(pin_site.error(format!("P{pin} is already assigned")));
                        }
                        self.pins.push((name, kind, pin));
                    }
                }
            }
            self.expect(";")?;
        }
        Ok(())
    }
    fn pin(&self, name: &str, kind: &str, at: Site) -> Result<u8> {
        let Some((_, dir, pin)) = self.pins.iter().find(|(s, _, _)| *s == name) else {
            return Err(at.error(format!("undeclared pin '{name}'")));
        };
        if *dir != kind {
            return Err(at.error(format!("{name} must be an {kind} pin")));
        }
        Ok(*pin)
    }
    fn pattern(&mut self) -> Result<String> {
        let mut bits = ['-'; 4];
        loop {
            let at = self.site();
            let name = self.name()?;
            let p = self.pin(name, "input", at)?;
            let index = 3 - p as usize;
            if bits[index] != '-' {
                return Err(at.error(format!("repeated condition on P{p}")));
            }
            self.expect("==")?;
            let site = self.site();
            bits[index] = match self.take()? {
                "HIGH" => '1',
                "LOW" => '0',
                _ => return Err(site.error("expected HIGH or LOW")),
            };
            if !self.accept("&&") {
                break;
            }
        }
        Ok(bits.iter().collect())
    }
    fn emit(&mut self, text: impl AsRef<str>, site: Site) {
        self.schedule.lines.push(Row::new(text.as_ref(), site));
    }
    fn jump(&mut self, target: &str, at: Site) {
        let last = self.schedule.lines.last_mut().unwrap();
        if last.label() || last.get("hit").is_some() {
            self.emit(format!("nop hit={target}"), at);
        } else {
            last.add("hit", target);
        }
    }
    fn guards(&mut self, at: Site) -> Result<()> {
        if self.guard.is_some() {
            return Err(at.error("combine guards in one abort/timeout pair per loop"));
        }
        let mut watch = String::from("watch");
        let abort = if self.accept("abort") {
            self.expect("when")?;
            let pat = self.pattern()?;
            self.expect(";")?;
            watch += &format!(" abort={pat} on_abort=release");
            Some(pat)
        } else {
            None
        };
        let timeout = self.accept("timeout");
        if timeout {
            let ticks = self.duration(Some(65535), false)?;
            self.expect(";")?;
            let target = if abort.is_some() {
                "recover"
            } else {
                "release"
            };
            watch += &format!(" timeout={ticks} on_timeout={target}");
        }
        self.guard = Some((abort, timeout));
        self.emit(watch, at);
        Ok(())
    }
    fn finish_loop(&mut self, at: Site) {
        let Some((abort, timeout)) = self.guard.take() else {
            self.jump("release", at);
            return;
        };
        if let Some(pattern) = abort {
            let lines = &mut self.schedule.lines;
            let last = lines.last().unwrap();
            // A matching final wait is preempted by WATCH. A timeout resumes
            // at that same wait with both guards disarmed.
            if last.op == "wait" && last.arg == format!("pins:{pattern}") {
                if timeout {
                    lines.insert(lines.len() - 1, Row::new("recover:", last.site));
                }
                self.jump("release", at);
                return;
            }
            self.emit("watch hit=release", at);
            if timeout {
                self.emit("recover:", at);
                self.emit(format!("wait pins:{pattern} hit=release"), at);
            }
        } else {
            self.emit("watch hit=release", at);
        }
    }
    fn address(&mut self) -> Result<usize> {
        let at = self.site();
        let name = self.take()?;
        let b = self.buffer(name).unwrap();
        self.expect("[")?;
        let i = self.number()?;
        self.expect("]")?;
        if i >= b.size as u64 {
            return Err(at.error(format!("index {i} outside {name}[{}]", b.size)));
        }
        Ok(b.address + i as usize)
    }
    fn receive(&mut self, at: Site) -> Result<()> {
        self.rx = Some(self.new_name()?);
        self.expect("=")?;
        if self.buffer(self.peek()).is_some() {
            let addr = self.address()?;
            self.expect(";")?;
            if !self.initialized.contains(&addr) {
                return Err(at.error("buffer byte must be written before reading"));
            }
            self.emit(format!("read_packet address={addr}"), at);
            return Ok(());
        }
        if self.received {
            return Err(at.error("only one received byte can be bound per loop"));
        }
        self.received = true;
        for token in ["spi", ".", "receive", "("] {
            self.expect(token)?;
        }
        if self.number()? != 8 {
            return Err(at.error("spi.receive requires an 8-bit command"));
        }
        self.expect(")")?;
        self.expect(";")?;
        let sck = self.pin("SCK", "input", at)?;
        let mosi = self.pin("MOSI", "input", at)?;
        self.emit(
            format!("transfer source=edge clock=P{sck} rx=P{mosi} finish_on_sample=1"),
            at,
        );
        Ok(())
    }
    fn require_rx(&mut self) -> Result<()> {
        if self.rx != Some(self.peek()) {
            return Err(self
                .site()
                .error("expected the name of the current byte bound by let"));
        }
        self.take()?;
        Ok(())
    }
    fn value(&mut self) -> Result<String> {
        if self.rx == Some(self.peek()) {
            self.take()?;
            return Ok("copy".into());
        }
        if self.variable(self.peek()) {
            return Ok(format!("restore {}", self.take()?));
        }
        if identifier(self.peek()) {
            return Err(self
                .site()
                .error(format!("unknown or overwritten byte '{}'", self.peek())));
        }
        Ok(format!("load 0x{:02x}", self.byte()?))
    }
    fn send_value(&mut self) -> Result<String> {
        for s in ["spi", ".", "send", "("] {
            self.expect(s)?;
        }
        let action = self.value()?;
        self.expect(")")?;
        self.expect(";")?;
        Ok(action)
    }
    fn transmit(&mut self, at: Site) -> Result<()> {
        let sck = self.pin("SCK", "input", at)?;
        let miso = self.pin("MISO", "output", at)?;
        let mode = if self.received { 3 } else { 0 };
        self.emit(
            format!("transfer source=edge mode={mode} clock=P{sck} tx=P{miso}"),
            at,
        );
        Ok(())
    }
    fn dispatch(&mut self, at: Site) -> Result<()> {
        self.require_rx()?;
        self.expect("{")?;
        let mut cases = Vec::new();
        let mut fallback = None;
        let mut keys = HashSet::new();
        while !self.accept("}") {
            let arm = self.site();
            let key = if self.accept("default") {
                None
            } else {
                Some(self.byte()?)
            };
            if !keys.insert(key) {
                return Err(arm.error("duplicate match arm"));
            }
            self.expect("=>")?;
            let action = self.send_value()?;
            if let Some(key) = key {
                cases.push((key, action, arm));
            } else {
                fallback = Some((action, arm));
            }
        }
        let Some((default, origin)) = fallback.filter(|_| !cases.is_empty()) else {
            return Err(at.error("match requires at least one byte and a default arm"));
        };
        let tag = self.schedule.lines.len();
        let size = cases.len();
        let mask = size - 1;
        let base = cases.iter().map(|c| c.0 as usize).min().unwrap();
        let dense = size > 1
            && size.is_power_of_two()
            && base & mask == 0
            && cases.iter().all(|c| (c.0 as usize) < base + size);
        if dense {
            self.emit(format!("dispatch {mask} when=byte:0x{:02x}:0x{base:02x} hit=table_{tag} miss=default_{tag}",255^mask),at);
            self.emit(format!("default_{tag}:"), origin);
            self.emit(format!("{default} hit=reply_{tag}"), origin);
            self.emit(format!(".align {size}"), at);
            self.emit(format!("table_{tag}:"), at);
            cases.sort_unstable_by_key(|c| c.0);
            for (_, action, arm) in cases {
                self.emit(format!("{action} hit=reply_{tag}"), arm);
            }
        } else {
            for (key, action, arm) in cases {
                self.emit(
                    format!("{action} when=byte:0x{key:02x} hit=reply_{tag} miss=next_{tag}_{key}"),
                    arm,
                );
                self.emit(format!("next_{tag}_{key}:"), arm);
            }
            self.emit(default, origin);
        }
        self.emit(format!("reply_{tag}:"), at);
        self.transmit(at)
    }
    fn conditional(&mut self, at: Site, depth: usize) -> Result<()> {
        let condition = if self.rx == Some(self.peek()) {
            self.take()?;
            let invert = self.accept("!=");
            if !invert {
                self.expect("==")?;
            }
            let mut condition = if self.variable(self.peek()) {
                let name = self.take()?;
                self.emit(format!("cmp {name}"), at);
                "equal".to_owned()
            } else {
                format!("byte:0x{:02x}", self.byte()?)
            };
            if invert {
                condition.insert(0, '!');
            }
            condition
        } else {
            format!("pins:{}", self.pattern()?)
        };
        let tag = self.schedule.lines.len();
        self.emit(format!("nop when={condition} miss=otherwise_{tag}"), at);
        self.block(depth + 1)?;
        if self.accept("else") {
            self.jump(&format!("end_{tag}"), at);
            self.emit(format!("otherwise_{tag}:"), at);
            self.block(depth + 1)?;
            self.emit(format!("end_{tag}:"), at);
        } else {
            self.emit(format!("otherwise_{tag}:"), at);
        }
        Ok(())
    }
    fn repeat(&mut self, at: Site, depth: usize) -> Result<()> {
        if self.repeating {
            return Err(at.error("nested repeat needs a second hardware counter"));
        }
        let count = self.byte()?;
        if count == 0 {
            return Err(at.error("repeat count must be positive"));
        }
        let label = format!("repeat_{}", self.schedule.lines.len());
        self.emit(format!("set_count {count}"), at);
        self.emit(format!("{label}:"), at);
        self.repeating = true;
        self.block(depth + 1)?;
        self.repeating = false;
        self.emit("dec", at);
        self.emit(format!("nop when=count hit={label} miss=end_{label}"), at);
        self.emit(format!("end_{label}:"), at);
        Ok(())
    }
    fn assignment(&mut self, at: Site) -> Result<()> {
        let name = self.take()?;
        if self.variable(name) {
            let site = self.site();
            let op = match self.take()? {
                "=" => "save",
                "+=" => "add",
                "^=" => "xor",
                _ => return Err(site.error("expected =, += or ^=")),
            };
            self.require_rx()?;
            self.emit(format!("{op} {name}"), at);
        } else {
            let pin = self.pin(name, "output", at)?;
            self.expect("=")?;
            let site = self.site();
            let level = match self.take()? {
                "LOW" => '0',
                "HIGH" => '1',
                "Z" => 'z',
                _ => return Err(site.error("expected HIGH, LOW or Z")),
            };
            self.emit(format!("nop pins={}", stdlib::level(pin, level)), at);
        }
        self.expect(";")
    }
    fn serial(&mut self, at: Site) -> Result<()> {
        let uart = self.take()? == "uart";
        self.expect(".")?;
        self.expect(if uart { "send" } else { "pulses" })?;
        self.expect("(")?;
        let name = self.name()?;
        let pin = self.pin(name, "output", at)?;
        self.expect(",")?;
        let action = self.value()?;
        self.expect(",")?;
        if uart {
            let bit = stdlib::bit_clocks(self.hz, self.number()?).map_err(|e| at.error(e))?;
            self.emit(format!("nop pins={}", stdlib::level(pin, '1')), at);
            self.emit(format!("{action} pins={}", stdlib::level(pin, '0')), at);
            for row in stdlib::uart_data(pin, bit) {
                self.emit(row, at);
            }
        } else {
            let period = self.duration(Some(4096), false)?;
            self.expect(",")?;
            let zero = self.duration(Some(4096), false)?;
            self.expect(",")?;
            let one = self.duration(Some(256), false)?;
            self.emit(action, at);
            self.emit(stdlib::pulse_train(pin, period, zero, one, 8, 0), at);
        }
        self.expect(")")?;
        self.expect(";")
    }
    fn block(&mut self, depth: usize) -> Result<()> {
        self.expect("{")?;
        if self.peek() == "}" {
            return Err(self.site().error("empty block"));
        }
        if depth >= pe_isa::ROWS {
            return Err(self.site().error("program exceeds 256 rows"));
        }
        while !self.accept("}") {
            let at = self.site();
            let first = self.peek();
            if depth > 0
                && (matches!(first, "let" | "abort" | "timeout") || self.buffer(first).is_some())
            {
                return Err(at.error(format!("{first} must be directly inside loop")));
            }
            match first {
                "abort" | "timeout" => self.guards(at)?,
                "wait" => {
                    self.take()?;
                    let pat = self.pattern()?;
                    self.emit(format!("wait pins:{pat}"), at);
                    self.expect(";")?;
                }
                "delay" => {
                    self.take()?;
                    let n = self.duration(Some(65536), false)?;
                    self.emit(format!("wait after:{n}"), at);
                    self.expect(";")?;
                }
                "let" => {
                    self.take()?;
                    self.receive(at)?;
                }
                _ if self.buffer(first).is_some() => {
                    let addr = self.address()?;
                    self.expect("=")?;
                    let action = self.value()?;
                    self.emit(action, at);
                    self.expect(";")?;
                    self.emit(format!("store_packet address={addr}"), at);
                    self.initialized.insert(addr);
                    self.rx = None;
                }
                "match" => {
                    self.take()?;
                    self.dispatch(at)?;
                }
                "if" => {
                    self.take()?;
                    self.conditional(at, depth)?;
                }
                "repeat" => {
                    self.take()?;
                    self.repeat(at, depth)?;
                }
                "spi" => {
                    let action = self.send_value()?;
                    self.emit(action, at);
                    self.transmit(at)?;
                }
                _ if self.variable(first) || self.pins.iter().any(|(n, _, _)| *n == first) => {
                    self.assignment(at)?
                }
                "uart" | "custom" => self.serial(at)?,
                _ => return Err(at.error(format!("expected a statement or '}}', got '{first}'"))),
            }
        }
        Ok(())
    }
    fn require_empty_channel(&self) -> Result<()> {
        let site = self.site();
        let s = &self.schedule;
        if !self.pins.is_empty()
            || !s.vars.is_empty()
            || !s.buffers.is_empty()
            || s.spi_clock.is_some()
            || s.budget.is_some()
        {
            return Err(site.error(format!(
                "{} owns the channel and must directly follow clock",
                self.peek()
            )));
        }
        Ok(())
    }
    fn library(&mut self) -> Result<Compilation> {
        let site = self.site();
        self.require_empty_channel()?;
        self.expect("use")?;
        let family = self.name()?;
        self.expect(".")?;
        let profile = format!("{family}.{}", self.name()?);
        self.expect("(")?;
        let mut options = Options::default();
        if !self.accept(")") {
            loop {
                let key = self.name()?;
                if options.numbers.contains_key(key) || options.symbols.contains_key(key) {
                    return Err(self.site().error(format!("duplicate option '{key}'")));
                }
                self.expect("=")?;
                if matches!(key, "phy" | "coding") {
                    options.symbols.insert(key, self.name()?);
                } else {
                    let n = match key {
                        "pin" => self.pin_number()? as u64,
                        "rate" => self.frequency()?,
                        "half" | "sample_delay" | "timeout" | "period" | "zero_high"
                        | "one_high" | "minimum" => self.duration(None, key == "sample_delay")?,
                        _ => self.number()?,
                    };
                    options.numbers.insert(key, n);
                }
                if self.accept(")") {
                    break;
                }
                self.expect(",")?;
            }
        }
        self.expect(";")?;
        self.end()?;
        stdlib::build(&profile, options, self.hz, self.optimize, site)
    }
    pub fn compile(mut self) -> Result<Compilation> {
        self.expect("protocol")?;
        self.name()?;
        self.expect("{")?;
        self.declarations()?;
        if self.peek() == "use" {
            return self.library();
        }
        if matches!(self.peek(), "tree" | "subtree") {
            self.require_empty_channel()?;
            return self.tree();
        }
        let at = self.site();
        self.expect("loop")?;
        self.emit("release:", at);
        self.emit("nop pins=zzzz sample=clear", at);
        self.block(0)?;
        self.finish_loop(at);
        self.end()?;
        let pins = self
            .pins
            .iter()
            .map(|(n, _, p)| (n.to_string(), *p))
            .collect();
        self.schedule.finish(self.hz, pins, self.optimize)
    }
}
