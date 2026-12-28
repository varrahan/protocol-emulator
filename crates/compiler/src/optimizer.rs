// SPDX-License-Identifier: Apache-2.0
//! Symbolic rows keep their source site and virtual register until scheduling
//! finishes. All control-flow indices here exclude dispatch padding.
use crate::{Buffer, Compilation, Report, Result, Site, Span};
use pe_isa::{ROWS, ROW_BYTES, SRAM_BYTES};
use std::cmp::Reverse;
use std::collections::{BTreeSet, HashMap};

pub(crate) struct Row {
    pub op: String,
    pub arg: String,
    fields: Vec<(String, String)>,
    pub site: Site,
}

impl Row {
    pub fn new(text: &str, site: Site) -> Self {
        let mut parts = text.split_whitespace().peekable();
        let op = parts.next().unwrap().to_owned();
        let arg = parts.next_if(|p| !p.contains('=')).unwrap_or("").to_owned();
        let fields = parts
            .map(|p| {
                let (k, v) = p.split_once('=').unwrap();
                (k.to_owned(), v.to_owned())
            })
            .collect();
        Self {
            op,
            arg,
            fields,
            site,
        }
    }

    pub fn get(&self, key: &str) -> Option<&str> {
        self.fields
            .iter()
            .find(|(k, _)| k == key)
            .map(|(_, v)| v.as_str())
    }

    pub fn add(&mut self, key: &str, value: &str) {
        self.fields.push((key.to_owned(), value.to_owned()));
    }

    pub fn label(&self) -> bool {
        self.op.ends_with(':')
    }

    fn reads(&self) -> bool {
        matches!(self.op.as_str(), "restore" | "cmp" | "add" | "xor")
    }
    fn writes(&self) -> bool {
        matches!(self.op.as_str(), "save" | "add" | "xor")
    }

    fn render(&self, output: &mut String) {
        if !self.label() {
            output.push_str("    ");
        }
        output.push_str(&self.op);
        if !self.arg.is_empty() {
            output.push(' ');
            output.push_str(&self.arg);
        }
        for (key, value) in &self.fields {
            output.push(' ');
            output.push_str(key);
            output.push('=');
            output.push_str(value);
        }
        output.push('\n');
    }

    fn ticks(&self) -> u64 {
        let when = if self.op == "wait" {
            &self.arg
        } else {
            self.get("when").unwrap_or("")
        };
        when.strip_prefix("after:")
            .map_or(1, |v| v.parse().unwrap())
    }

    fn cost(&self) -> Span {
        let n = |k| self.get(k).unwrap().parse::<u64>().unwrap();
        let ticks = match self.op.as_str() {
            "pulses" => 1 + n("bits") * n("period"),
            "transfer" if self.get("source") == Some("edge") => {
                let minimum = if self.get("finish_on_sample").is_some() {
                    16
                } else {
                    17
                };
                return Span {
                    minimum,
                    maximum: None,
                };
            }
            "transfer" => 1 + 8 * (n("first") + n("second")),
            "wait" if self.arg.starts_with("pins:") => {
                return Span {
                    minimum: 1,
                    maximum: None,
                }
            }
            "store_packet" => 5,
            "read_packet" => 7,
            _ => self.ticks(),
        };
        Span::exact(ticks)
    }
}

fn fuse(lines: Vec<Row>) -> Vec<Row> {
    let mut output: Vec<Row> = Vec::with_capacity(lines.len());
    let mut armed = false;
    for mut row in lines {
        if row.op == "watch" {
            armed = row.get("abort").is_some() || row.get("timeout").is_some();
        }
        let pins = row.op == "nop" && row.get("pins").is_some();
        let ordinary =
            pins || row.reads() || row.writes() || matches!(row.op.as_str(), "load" | "copy");
        if ordinary && row.fields.iter().all(|(k, _)| k == "pins" || k == "hit") {
            if let Some(prev) = output.last() {
                let delay =
                    prev.op == "wait" && prev.arg.starts_with("after:") && prev.fields.is_empty();
                // A guard could observe an interrupted register update. Only
                // defer it to the pin transition when no guard is armed.
                let write = pins
                    && !armed
                    && prev.writes()
                    && prev
                        .fields
                        .iter()
                        .all(|(k, v)| k == "when" && v.starts_with("after:"));
                if (delay || write) && prev.ticks() < 65536 {
                    row.add("when", &format!("after:{}", prev.ticks() + 1));
                    let prev = output.pop().unwrap();
                    if write {
                        row.op = prev.op;
                        row.arg = prev.arg;
                    }
                }
            }
        }
        output.push(row);
    }
    output
}

struct Flow<'a> {
    rows: Vec<&'a Row>,
    next: Vec<Vec<usize>>,
    interrupts: Vec<Vec<usize>>,
    padding: usize,
}

impl<'a> Flow<'a> {
    fn new(lines: &'a [Row]) -> Result<Self> {
        let mut rows = Vec::new();
        let mut labels = HashMap::new();
        let mut padding = 0;
        for row in lines {
            if let Some(name) = row.op.strip_suffix(':') {
                labels.insert(name, rows.len());
            } else if row.op == ".align" {
                let align: usize = row.arg.parse().unwrap();
                padding += (align - (rows.len() + padding) % align) % align;
            } else {
                rows.push(row);
            }
            if rows.len() + padding > ROWS {
                return Err(row.site.error("program exceeds 256 rows"));
            }
        }
        let mut next = Vec::new();
        let mut interrupts = Vec::new();
        let mut handlers = Vec::new();
        for (i, row) in rows.iter().enumerate() {
            if labels.get("recover") == Some(&i) {
                handlers.clear();
            }
            let hit = row.get("hit").map_or(i + 1, |s| labels[s]);
            let mask = if row.op == "dispatch" {
                row.arg.parse::<usize>().unwrap()
            } else {
                0
            };
            let mut targets: Vec<_> = (hit..=hit + mask).collect();
            if let Some(miss) = row.get("miss") {
                targets.push(labels[miss]);
            }
            next.push(targets);
            // WATCH can fire before a disarm or a write on this row.
            interrupts.push(handlers.clone());
            if row.op == "watch" {
                handlers = ["on_abort", "on_timeout"]
                    .iter()
                    .filter_map(|key| row.get(key))
                    .map(|s| labels[s])
                    .collect();
            }
        }
        Ok(Self {
            rows,
            next,
            interrupts,
            padding,
        })
    }

    fn allocate(
        &self,
        declarations: &[(String, Site)],
        optimize: bool,
    ) -> Result<Vec<(String, u8)>> {
        if !optimize {
            if declarations.len() > 4 {
                return Err(declarations[4]
                    .1
                    .error("only four byte registers without optimization"));
            }
            return Ok(declarations
                .iter()
                .enumerate()
                .map(|(i, (s, _))| (s.clone(), i as u8))
                .collect());
        }
        let used: BTreeSet<_> = self
            .rows
            .iter()
            .filter(|r| r.reads() || r.writes())
            .map(|r| r.arg.as_str())
            .collect();
        let names: Vec<_> = declarations
            .iter()
            .filter(|(s, _)| used.contains(s.as_str()))
            .collect();
        if names.is_empty() {
            return Ok(Vec::new());
        }
        let ids: HashMap<_, _> = names
            .iter()
            .enumerate()
            .map(|(i, (s, _))| (s.as_str(), i))
            .collect();
        let mut live = vec![BTreeSet::new(); self.rows.len()];
        let mut changed = true;
        while changed {
            changed = false;
            for (pc, row) in self.rows.iter().enumerate().rev() {
                let mut before = union(&live, &self.next[pc]);
                if row.writes() {
                    before.remove(&ids[row.arg.as_str()]);
                }
                if row.reads() {
                    before.insert(ids[row.arg.as_str()]);
                }
                before.extend(union(&live, &self.interrupts[pc]));
                if before != live[pc] {
                    live[pc] = before;
                    changed = true;
                }
            }
        }
        let error = || {
            names
                .last()
                .unwrap()
                .1
                .error("live byte values require more than four registers")
        };
        let mut graph = vec![BTreeSet::new(); names.len()];
        for (pc, row) in self.rows.iter().enumerate() {
            // Even a dead write clobbers its destination on normal completion.
            let mut after = union(&live, &self.next[pc]);
            if row.writes() {
                after.insert(ids[row.arg.as_str()]);
            }
            for group in [&live[pc], &after] {
                if group.len() > 4 {
                    return Err(error());
                }
                for &i in group {
                    graph[i].extend(group.iter().copied().filter(|&j| i != j));
                }
            }
        }
        let mut colors = vec![None; names.len()];
        if !color(&graph, &mut colors, 0) {
            return Err(error());
        }
        Ok(names
            .iter()
            .zip(colors)
            .map(|((s, _), r)| (s.clone(), r.unwrap()))
            .collect())
    }

    // Frontend loops have one outer backedge and non-nested counted repeats.
    // Revisit a repeat's body once per iteration, merging forward branch costs.
    fn timing(&self, start: usize, reply: bool) -> Option<Span> {
        let mut pending = vec![None; self.rows.len() + 1];
        pending[start] = Some(Span::exact(0));
        let mut result = None;
        let mut remaining = 0usize;
        let mut pc = start;
        while pc < self.rows.len() {
            let Some(elapsed) = pending[pc].take() else {
                pc += 1;
                continue;
            };
            let row = self.rows[pc];
            if reply
                && row.op == "transfer"
                && row.get("source") == Some("edge")
                && row.get("tx").is_some()
            {
                elapsed.plus(Span::exact(1)).merge_into(&mut result);
                pc += 1;
                continue;
            }
            let end = elapsed.plus(row.cost());
            if row.op == "set_count" {
                remaining = row.arg.parse().unwrap();
            }
            let targets = &self.next[pc];
            if row.get("when") == Some("count") {
                remaining -= 1;
                pc = targets[usize::from(remaining == 0)];
                end.merge_into(&mut pending[pc]);
                continue;
            }
            for &dest in targets {
                if dest == 0 {
                    if !reply {
                        end.merge_into(&mut result);
                    }
                } else {
                    end.merge_into(&mut pending[dest]);
                }
            }
            pc += 1;
        }
        result
    }
}

fn union(live: &[BTreeSet<usize>], targets: &[usize]) -> BTreeSet<usize> {
    targets
        .iter()
        .flat_map(|&i| live[i].iter().copied())
        .collect()
}

// Highest saturation first, then degree, then declaration order. All unused
// colors are interchangeable, so try just the first one when backtracking.
fn color(graph: &[BTreeSet<usize>], colors: &mut [Option<u8>], used: u8) -> bool {
    let choice = (0..graph.len())
        .filter(|&i| colors[i].is_none())
        .map(|i| {
            let mask = graph[i]
                .iter()
                .filter_map(|&j| colors[j])
                .fold(0u8, |mask, c| mask | (1 << c));
            (i, mask)
        })
        .max_by_key(|&(i, m)| (m.count_ones(), graph[i].len(), Reverse(i)));
    let Some((i, mask)) = choice else { return true };
    for c in 0..4.min(used + 1) {
        if mask & (1 << c) == 0 {
            colors[i] = Some(c);
            if color(graph, colors, used.max(c + 1)) {
                return true;
            }
            colors[i] = None;
        }
    }
    false
}

impl Span {
    fn exact(n: u64) -> Self {
        Self {
            minimum: n,
            maximum: Some(n),
        }
    }
    fn plus(self, rhs: Self) -> Self {
        Self {
            minimum: self.minimum + rhs.minimum,
            maximum: self.maximum.zip(rhs.maximum).map(|(a, b)| a + b),
        }
    }
    fn merge_into(self, dst: &mut Option<Self>) {
        *dst = Some(match *dst {
            Some(other) => Self {
                minimum: self.minimum.min(other.minimum),
                maximum: self.maximum.zip(other.maximum).map(|(a, b)| a.max(b)),
            },
            None => self,
        });
    }
}

#[derive(Default)]
pub(crate) struct Schedule {
    pub lines: Vec<Row>,
    pub vars: Vec<(String, Site)>,
    pub buffers: Vec<(String, Buffer)>,
    pub buffer_origin: Option<Site>,
    pub budget: Option<(u64, Site)>,
    pub spi_clock: Option<(u64, Site)>,
}

impl Schedule {
    pub fn free_end(&self) -> usize {
        self.buffers.last().map_or(SRAM_BYTES, |(_, b)| b.address)
    }

    pub fn finish(
        mut self,
        hz: u64,
        pins: Vec<(String, u8)>,
        optimize: bool,
    ) -> Result<Compilation> {
        let before = self.lines.len();
        if optimize {
            self.lines = fuse(self.lines);
        }
        let flow = Flow::new(&self.lines)?;
        let rows = flow.rows.len() + flow.padding;
        if rows * ROW_BYTES > self.free_end() {
            return Err(self.buffer_origin.unwrap().error(format!(
                "{} code bytes overlap allocated buffers at {}",
                rows * ROW_BYTES,
                self.free_end()
            )));
        }
        let registers = flow.allocate(&self.vars, optimize)?;
        let loop_clocks = flow.timing(0, false);
        let reply = flow
            .rows
            .iter()
            .position(|r| r.op == "transfer" && r.get("rx").is_some())
            .and_then(|i| flow.timing(i + 1, true));
        if let Some((limit, site)) = self.budget {
            let span = loop_clocks.ok_or_else(|| site.error("missing normal loop path"))?;
            if span.maximum.map_or(true, |n| n > limit) {
                return Err(site.error(format!(
                    "loop takes {span} clocks, cannot guarantee budget of {limit}"
                )));
            }
        }
        if let Some((rate, site)) = self.spi_clock {
            let span = reply
                .ok_or_else(|| site.error("spi_clock requires a command followed by a reply"))?;
            let max = span
                .maximum
                .ok_or_else(|| site.error("SPI reply time is unbounded"))?;
            let gap = hz / rate / 2;
            if gap <= max {
                return Err(site.error(format!(
                    "SPI half period allows {gap} clocks, reply needs an edge gap of at least {}",
                    max + 1
                )));
            }
        }
        let report = Report {
            clock_hz: hz,
            rows,
            padding: flow.padding,
            fused: before - self.lines.len(),
            registers,
            buffers: self.buffers,
            loop_clocks,
            reply,
        };
        let mut assembly = String::new();
        for row in &mut self.lines {
            if row.reads() || row.writes() {
                let (_, reg) = report
                    .registers
                    .iter()
                    .find(|(name, _)| *name == row.arg)
                    .unwrap();
                row.arg = format!("R{reg}");
            }
            row.render(&mut assembly);
        }
        let program = pe_assembler::assemble(&assembly)
            .map_err(|e| self.lines[e.location.line - 1].site.error(e.message))?;
        let source_lines = program
            .locations
            .iter()
            .map(|l| self.lines[l.line - 1].site.line)
            .collect();
        Ok(Compilation {
            assembly,
            program,
            report,
            source_lines,
            pins,
        })
    }
}
