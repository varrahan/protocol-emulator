// SPDX-License-Identifier: Apache-2.0
//! Two-pass assembler for the Protocol Emulator. No external tools or Python
//! runtime are needed to assemble text.
#![forbid(unsafe_code)]

mod parse;
pub use parse::parse_instruction;

/// Parse a nonnegative integer literal using the assembly radix and separator rules.
pub fn integer(text: &str) -> Result<u64, String> {
    parse::number(text)
}

use pe_isa::{Crc, ROWS};
use std::{borrow::Cow, collections::HashMap, fmt};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Location {
    pub line: usize,
    pub expansion: Option<(String, usize)>,
}

impl Location {
    fn new(line: usize) -> Self {
        Self {
            line,
            expansion: None,
        }
    }

    fn error(&self, message: impl Into<String>) -> AssemblyError {
        AssemblyError {
            location: self.clone(),
            message: message.into(),
        }
    }
}

#[derive(Debug)]
pub struct AssemblyError {
    pub location: Location,
    pub message: String,
}

impl fmt::Display for AssemblyError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.location.line)?;
        if let Some((name, line)) = &self.location.expansion {
            write!(f, " (macro {name}, line {line})")?;
        }
        write!(f, ": {}", self.message)
    }
}

impl std::error::Error for AssemblyError {}

#[derive(Debug)]
pub struct Program {
    pub words: Vec<u64>,
    pub labels: Vec<(String, usize)>,
    pub locations: Vec<Location>,
}

impl Program {
    pub fn image(&self) -> Vec<u8> {
        self.words.iter().flat_map(|w| w.to_be_bytes()).collect()
    }
}

fn name(s: &str) -> bool {
    !s.is_empty()
        && !s.as_bytes()[0].is_ascii_digit()
        && s.bytes().all(|c| c == b'_' || c.is_ascii_alphanumeric())
}

type Constants<'a> = HashMap<&'a str, String>;
type Labels<'a> = HashMap<&'a str, usize>;

/// A single substitution pass, with parameters shadowing constants. Lines
/// without substitutions continue to borrow the original assembly text.
fn expand<'a>(
    s: &'a str,
    constants: &Constants,
    params: &[&str],
    args: &[&str],
) -> Result<Cow<'a, str>, String> {
    if !s.contains('$') {
        return Ok(Cow::Borrowed(s));
    }
    let mut rest = s;
    let mut out = String::with_capacity(s.len());
    while let Some((before, suffix)) = rest.split_once('$') {
        out.push_str(before);
        if let Some(tail) = suffix.strip_prefix('$') {
            out.push('$');
            rest = tail;
            continue;
        }
        let (key, tail) = if let Some(braced) = suffix.strip_prefix('{') {
            braced.split_once('}').ok_or("unterminated substitution")?
        } else {
            let n = suffix
                .bytes()
                .take_while(|c| *c == b'_' || c.is_ascii_alphanumeric())
                .count();
            suffix.split_at(n)
        };
        if !name(key) {
            return Err("invalid substitution".into());
        }
        let value = params
            .iter()
            .position(|p| *p == key)
            .map(|i| args[i])
            .or_else(|| constants.get(key).map(String::as_str))
            .ok_or_else(|| format!("undefined constant or parameter ${key}"))?;
        out.push_str(value);
        rest = tail;
    }
    out.push_str(rest);
    Ok(Cow::Owned(out))
}

struct Macro<'a> {
    params: Vec<&'a str>,
    body: Vec<(usize, &'a str, &'a str)>,
}

struct Statement<'a> {
    op: &'a str,
    args: Cow<'a, str>,
    loc: Location,
}

#[derive(Default)]
struct Layout<'a> {
    labels: Labels<'a>,
    ordered: Vec<(String, usize)>,
    statements: Vec<Statement<'a>>,
    rows: usize,
}

impl<'a> Layout<'a> {
    fn push(
        &mut self,
        op: &'a str,
        args: Cow<'a, str>,
        loc: Location,
    ) -> Result<(), AssemblyError> {
        if op == ".align" {
            let size: usize = parse::number(&args).map_err(|e| loc.error(e))?;
            if !size.is_power_of_two() || size > ROWS {
                return Err(loc.error("alignment must be a power of two in 1..256"));
            }
            while self.rows % size != 0 {
                self.push("halt", Cow::Borrowed(""), loc.clone())?;
            }
            return Ok(());
        }
        self.rows += if op == "crc" { Crc::ROWS } else { 1 };
        if self.rows > ROWS {
            return Err(loc.error("program exceeds 256 rows"));
        }
        self.statements.push(Statement { op, args, loc });
        Ok(())
    }

    fn encode(self) -> Result<Program, AssemblyError> {
        let mut words = Vec::with_capacity(self.rows);
        let mut locations = Vec::with_capacity(self.rows);
        for Statement { op, args, loc } in self.statements {
            parse::encode(op, &args, &self.labels, self.rows, &mut words)
                .map_err(|e| loc.error(e))?;
            locations.resize(words.len(), loc);
        }
        Ok(Program {
            words,
            labels: self.ordered,
            locations,
        })
    }
}

fn split(s: &str) -> (&str, &str) {
    s.split_once(char::is_whitespace)
        .map_or((s, ""), |(op, args)| (op, args.trim_start()))
}

/// Expand constants and non-nested macros, lay out labels and alignment, then
/// resolve targets and validate instructions against the final code size.
pub fn assemble(source: &str) -> Result<Program, AssemblyError> {
    let mut layout = Layout::default();
    let mut constants = Constants::new();
    let mut macros = HashMap::new();
    let mut lines = source.lines().enumerate().filter_map(|(i, line)| {
        let text = line
            .split_once(';')
            .map_or(line, |(before, _)| before)
            .trim();
        (!text.is_empty()).then_some((i + 1, text))
    });
    let mut last = 1;
    while let Some((line, text)) = lines.next() {
        last = line;
        let loc = Location::new(line);
        let (mut op, mut args) = split(text);
        if let Some(label) = op.strip_suffix(':') {
            if !name(label) {
                return Err(loc.error(format!("invalid label '{label}'")));
            }
            if layout.labels.insert(label, layout.rows).is_some() {
                return Err(loc.error(format!("duplicate label '{label}'")));
            }
            layout.ordered.push((label.to_owned(), layout.rows));
            if args.is_empty() {
                continue;
            }
            (op, args) = split(args);
        }
        if op == ".const" {
            let (key, value) = split(args);
            if !name(key) || value.is_empty() || value.contains(char::is_whitespace) {
                return Err(loc.error("expected .const NAME VALUE"));
            }
            if constants.contains_key(key) {
                return Err(loc.error(format!("duplicate constant '{key}'")));
            }
            let value = expand(value, &constants, &[], &[]).map_err(|e| loc.error(e))?;
            constants.insert(key, value.into_owned());
            continue;
        }
        if op == ".macro" {
            let (key, params) = split(args);
            if !name(key) || macros.contains_key(key) || parse::instruction(key) {
                return Err(loc.error(format!("invalid, duplicate or reserved macro name '{key}'")));
            }
            let mut def = Macro {
                params: Vec::new(),
                body: Vec::new(),
            };
            for param in params.split_whitespace() {
                if !name(param) || def.params.contains(&param) {
                    return Err(loc.error("invalid or duplicate macro parameter"));
                }
                def.params.push(param);
            }
            loop {
                let (body_line, text) = lines
                    .next()
                    .ok_or_else(|| loc.error(format!("unterminated macro '{key}'")))?;
                if text == ".endm" {
                    break;
                }
                let (insn, operands) = split(text);
                if !parse::instruction(insn) {
                    return Err(Location::new(body_line)
                        .error("macro bodies may contain only instructions"));
                }
                def.body.push((body_line, insn, operands));
            }
            if def.body.is_empty() {
                return Err(loc.error(format!("empty macro '{key}'")));
            }
            macros.insert(key, def);
            continue;
        }
        let args = expand(args, &constants, &[], &[]).map_err(|e| loc.error(e))?;
        if let Some(def) = macros.get(op) {
            let values: Vec<_> = args.split_whitespace().collect();
            if values.len() != def.params.len() {
                return Err(loc.error(format!("{op} expects {} arguments", def.params.len())));
            }
            for &(body_line, insn, operands) in &def.body {
                let at = Location {
                    line,
                    expansion: Some((op.to_owned(), body_line)),
                };
                let expanded =
                    expand(operands, &constants, &def.params, &values).map_err(|e| at.error(e))?;
                layout.push(insn, expanded, at)?;
            }
        } else {
            layout.push(op, args, loc)?;
        }
    }
    if layout.rows == 0 {
        return Err(Location::new(last).error("empty table"));
    }
    layout.encode()
}
