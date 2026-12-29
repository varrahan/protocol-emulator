// SPDX-License-Identifier: Apache-2.0
//! Compile memoryful behavior trees to ordinary hit/miss edges. Only leaves,
//! watchdog setup/cleanup and terminal HALTs occupy channel SRAM.
use super::Parser;
use crate::{Buffer, Compilation, Report, Result, Site};
use pe_isa::{Instruction, Op, Packet, SRAM_BYTES};
use std::collections::HashMap;
use std::fmt::Write;
use std::rc::Rc;

const MAX_DEPTH: usize = 64;
type Tree<'a> = Rc<Node<'a>>;

struct Node<'a> {
    site: Site,
    kind: Kind<'a>,
}

enum Kind<'a> {
    Sequence(Vec<Tree<'a>>),
    Fallback(Vec<Tree<'a>>),
    Timeout(u64, Tree<'a>),
    Condition(&'a str),
    Wait(&'a str),
    Action(&'a str, Instruction),
}

impl<'a> Parser<'a> {
    fn leaf(&mut self, kind: &str) -> Result<Kind<'a>> {
        let site = self.site();
        let text = self
            .take()?
            .strip_prefix('"')
            .and_then(|s| s.strip_suffix('"'))
            .map(str::trim)
            .filter(|s| !s.is_empty() && !s.contains([';', '$']))
            .ok_or_else(|| site.error("expected one nonempty quoted predicate or instruction"))?;
        self.expect(";")?;
        if kind == "action" {
            let (action, hit) = pe_assembler::parse_instruction(text).map_err(|e| site.error(e))?;
            let allowed = match action {
                Instruction::Rule(r) => {
                    r.miss.is_none() && !matches!(r.op, Op::Dispatch | Op::Halt)
                }
                Instruction::Watch { .. } | Instruction::Link(_) => false,
                Instruction::Packet(p) => matches!(p, Packet::Store { .. } | Packet::Read { .. }),
                _ => true,
            };
            if hit.is_some() || !allowed {
                return Err(site.error("expected one tree action without control flow"));
            }
            return Ok(Kind::Action(text, action));
        }
        if text.contains(char::is_whitespace) {
            return Err(site.error("expected one predicate without actions"));
        }
        if kind == "wait" {
            Ok(Kind::Wait(text))
        } else if text.trim_start_matches('!').starts_with("after:") {
            Err(site.error("use wait for a delay, a condition only tests once"))
        } else {
            Ok(Kind::Condition(text))
        }
    }

    fn node(&mut self, names: &HashMap<&str, Tree<'a>>, depth: usize) -> Result<Tree<'a>> {
        let site = self.site();
        if depth >= MAX_DEPTH {
            return Err(site.error("tree exceeds 64 levels"));
        }
        let kind = match self.take()? {
            op @ ("sequence" | "fallback") => {
                self.expect("{")?;
                let mut children = Vec::new();
                while !self.accept("}") {
                    children.push(self.node(names, depth + 1)?);
                }
                if children.is_empty() {
                    return Err(site.error(format!("empty {op}")));
                }
                if op == "sequence" {
                    Kind::Sequence(children)
                } else {
                    Kind::Fallback(children)
                }
            }
            "retry" => {
                // A bounded retry is a short-circuit fallback. Share the syntax
                // tree and let lower() account for every expanded row. This
                // leaves the user's counter and hardware WATCH untouched.
                let attempts = self.byte()?;
                if attempts == 0 {
                    return Err(site.error("retry needs 1..255 attempts"));
                }
                let child = self.node(names, depth + 1)?;
                Kind::Fallback(vec![child; usize::from(attempts)])
            }
            "timeout" => {
                let ticks = self.duration(Some(65535), false)?;
                Kind::Timeout(ticks, self.node(names, depth + 1)?)
            }
            "tick" => {
                let name = self.name()?;
                self.expect(";")?;
                return names
                    .get(name)
                    .cloned()
                    .ok_or_else(|| site.error(format!("undefined subtree '{name}'")));
            }
            op @ ("condition" | "wait" | "action") => self.leaf(op)?,
            op => return Err(site.error(format!("expected a tree node, got '{op}'"))),
        };
        Ok(Rc::new(Node { site, kind }))
    }

    pub(super) fn tree(&mut self) -> Result<Compilation> {
        let mut names = HashMap::new();
        while self.accept("subtree") {
            let at = self.site();
            let name = self.name()?;
            // Only previously defined trees are visible, so calls cannot cycle.
            let node = self.node(&names, 0)?;
            if names.insert(name, node).is_some() {
                return Err(at.error(format!("duplicate subtree '{name}'")));
            }
        }
        self.expect("tree")?;
        let root = self.node(&names, 0)?;
        self.end()?;

        let mut code = Code::default();
        let can_fail = code.lower(&root, "bt_success", "bt_failure", false, 0)?;
        code.bind(root.site, "bt_success");
        code.row(root.site, "halt")?;
        if can_fail {
            code.bind(root.site, "bt_failure");
            code.row(root.site, "halt")?;
        }
        let program = pe_assembler::assemble(&code.text)
            .map_err(|e| code.sites[e.location.line - 1].error(e.message))?;
        let source_lines = program
            .locations
            .iter()
            .map(|l| code.sites[l.line - 1].line)
            .collect();
        code.report.clock_hz = self.hz;
        Ok(Compilation {
            program,
            assembly: code.text,
            report: code.report,
            source_lines,
            pins: Vec::new(),
        })
    }
}

#[derive(Default)]
struct Code {
    text: String,
    sites: Vec<Site>,
    report: Report,
    labels: usize,
}

impl Code {
    fn label(&mut self) -> String {
        self.labels += 1;
        format!("bt_{}", self.labels)
    }

    fn bind(&mut self, site: Site, label: &str) {
        writeln!(self.text, "{label}:").unwrap();
        self.sites.push(site);
    }

    fn row(&mut self, site: Site, text: &str) -> Result<()> {
        if self.report.rows == pe_isa::ROWS {
            return Err(site.error("tree exceeds 256 rows including terminal instructions"));
        }
        self.report.rows += 1;
        writeln!(self.text, "    {text}").unwrap();
        self.sites.push(site);
        Ok(())
    }

    fn resources(&mut self, action: Instruction) {
        match action {
            Instruction::Rule(r) if r.op.is_register() => {
                if !self.report.registers.iter().any(|(_, reg)| *reg == r.imm) {
                    self.report.registers.push((format!("R{}", r.imm), r.imm));
                }
            }
            Instruction::Packet(Packet::Store { address, .. } | Packet::Read { address }) => {
                // Keep the contiguous gap between code and the lowest raw
                // byte address free. The ISA checks every access against code.
                let base = self
                    .report
                    .buffers
                    .first()
                    .map_or(SRAM_BYTES, |(_, b)| b.address);
                let address = base.min(address as usize);
                self.report.buffers = vec![(
                    "scratch".into(),
                    Buffer {
                        address,
                        size: SRAM_BYTES - address,
                    },
                )];
            }
            _ => {}
        }
    }

    // Return whether any emitted edge targets 'fail'. This avoids an unused
    // disarm row around waits and transfers that can only finish or time out.
    fn lower(
        &mut self,
        node: &Node,
        ok: &str,
        fail: &str,
        armed: bool,
        depth: usize,
    ) -> Result<bool> {
        let site = node.site;
        if depth >= MAX_DEPTH {
            return Err(site.error("expanded tree exceeds 64 levels"));
        }
        match &node.kind {
            Kind::Sequence(children) | Kind::Fallback(children) => {
                let sequence = matches!(node.kind, Kind::Sequence(_));
                let (last, prefix) = children.split_last().unwrap();
                let mut can_fail = false;
                for child in prefix {
                    let next = self.label();
                    if sequence {
                        can_fail |= self.lower(child, &next, fail, armed, depth + 1)?;
                    } else {
                        self.lower(child, ok, &next, armed, depth + 1)?;
                    }
                    self.bind(site, &next);
                }
                can_fail |= self.lower(last, ok, fail, armed, depth + 1)?;
                Ok(can_fail)
            }
            Kind::Timeout(ticks, child) => {
                if armed {
                    return Err(site.error("nested timeouts need more than one hardware WATCH"));
                }
                let success = self.label();
                let failure = self.label();
                self.row(site, &format!("watch timeout={ticks} on_timeout={fail}"))?;
                let can_fail = self.lower(child, &success, &failure, true, depth + 1)?;
                // Expiry already disarms the watchdog. Both ordinary exits
                // must explicitly disarm it before entering a sibling.
                self.bind(site, &success);
                self.row(site, &format!("watch hit={ok}"))?;
                if can_fail {
                    self.bind(site, &failure);
                    self.row(site, &format!("watch hit={fail}"))?;
                }
                Ok(true)
            }
            Kind::Condition(p) => {
                self.row(site, &format!("nop when={p} hit={ok} miss={fail}"))?;
                Ok(true)
            }
            Kind::Wait(p) => {
                self.row(site, &format!("wait {p} hit={ok}"))?;
                Ok(false)
            }
            Kind::Action(a, instruction) => {
                self.resources(*instruction);
                self.row(site, &format!("{a} hit={ok}"))?;
                Ok(false)
            }
        }
    }
}
