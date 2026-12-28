// SPDX-License-Identifier: Apache-2.0
//! Native .pe frontend, protocol library and scheduler for one hardware lane.
#![forbid(unsafe_code)]

mod lexer;
mod optimizer;
mod parser;
mod stdlib;

use pe_assembler::Program;
use pe_isa::{ROW_BYTES, SRAM_BYTES};
use std::fmt;

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub struct Site {
    pub line: usize,
    pub column: usize,
}

#[derive(Debug)]
pub struct Diagnostic {
    pub site: Site,
    pub message: String,
}

impl Site {
    fn error(self, message: impl Into<String>) -> Diagnostic {
        Diagnostic {
            site: self,
            message: message.into(),
        }
    }
}

impl fmt::Display for Diagnostic {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "{}:{}: {}",
            self.site.line, self.site.column, self.message
        )
    }
}

impl std::error::Error for Diagnostic {}
type Result<T> = std::result::Result<T, Diagnostic>;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Buffer {
    pub address: usize,
    pub size: usize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Span {
    pub minimum: u64,
    /// None means the operation can wait indefinitely for an external input.
    pub maximum: Option<u64>,
}

impl fmt::Display for Span {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self.maximum {
            Some(m) if m == self.minimum => write!(f, "{m}"),
            Some(m) => write!(f, "{}..{m}", self.minimum),
            None => write!(f, "{}..unbounded", self.minimum),
        }
    }
}

#[derive(Debug, Default)]
pub struct Report {
    pub clock_hz: u64,
    pub rows: usize,
    pub padding: usize,
    pub fused: usize,
    pub registers: Vec<(String, u8)>,
    pub buffers: Vec<(String, Buffer)>,
    pub loop_clocks: Option<Span>,
    pub reply: Option<Span>,
}

impl Report {
    pub fn free_bytes(&self) -> usize {
        SRAM_BYTES - self.rows * ROW_BYTES - self.buffers.iter().map(|(_, b)| b.size).sum::<usize>()
    }
}

impl fmt::Display for Report {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        writeln!(f, "Clock {} Hz", self.clock_hz)?;
        writeln!(
            f,
            "Code {}/256 rows ({} bytes, {} padding rows)",
            self.rows,
            self.rows * ROW_BYTES,
            self.padding
        )?;
        writeln!(f, "Fused {} rows", self.fused)?;
        let used = self
            .registers
            .iter()
            .fold(0u8, |mask, (_, reg)| mask | (1 << reg));
        write!(f, "Registers {}/4", used.count_ones())?;
        for (i, (name, reg)) in self.registers.iter().enumerate() {
            write!(f, "{}{name}=R{reg}", if i == 0 { "  " } else { ", " })?;
        }
        for (name, b) in &self.buffers {
            write!(
                f,
                "\nBuffer {name} SRAM [{}, {})",
                b.address,
                b.address + b.size
            )?;
        }
        writeln!(f, "\nFree SRAM {} bytes", self.free_bytes())?;
        if let Some(span) = self.loop_clocks {
            write!(f, "Normal loop {span} clocks (excluding guard exits)")?;
        } else {
            write!(f, "Scheduled channel program (no structured loop timing)")?;
        }
        if let Some(reply) = self.reply {
            write!(f, "\nSPI final sample to reply issue {reply} clocks")?;
            if let Some(n) = reply.maximum {
                write!(f, "\nRequired synchronized edge gap >= {} clocks", n + 1)?;
            }
        }
        Ok(())
    }
}

#[derive(Debug)]
pub struct Compilation {
    pub assembly: String,
    pub program: Program,
    pub report: Report,
    /// One original .pe line per physical row, including alignment and CRC rows.
    pub source_lines: Vec<usize>,
    pub pins: Vec<(String, u8)>,
}

/// Parse a complete protocol, lower to symbolic assembly and encode it using
/// pe-assembler. Disabling optimization keeps layout and timing checks active.
pub fn compile_source(source: &str, optimize: bool) -> Result<Compilation> {
    parser::Parser::new(source, optimize).compile()
}
