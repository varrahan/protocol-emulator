// SPDX-License-Identifier: Apache-2.0
#![forbid(unsafe_code)]

use pe_assembler::{assemble, Program};
use pe_compiler::{compile_source, Compilation};
use std::env;
use std::error::Error;
use std::fs;
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

const USAGE: &str =
    "Usage: pec compile FILE.pe [-o FILE.bin|FILE.asm | --debug-info] [-S] [--report] [--no-opt]
       pec assemble FILE.asm|EXAMPLE [-o FILE.bin | --debug-info]

Compile prints assembly by default. Use -S to force text output.
Assemble prints a listing by default. Use -o/--output to write an image.
Use --debug-info to print symbols, words and source locations for the debugger.
Named examples use assembly files in the stdlib directory beside pec.";

// One record per line. All names are identifiers; only the final field of
// a row (the assembly statement) can contain spaces.
fn debug_info(program: &Program, assembly: &str, compiled: Option<&Compilation>) -> io::Result<()> {
    let mut out = io::BufWriter::new(io::stdout().lock());
    if let Some(c) = compiled {
        writeln!(out, "clock {}", c.report.clock_hz)?;
        for (name, pin) in &c.pins {
            writeln!(out, "pin {name} {pin}")?;
        }
        for (name, reg) in &c.report.registers {
            writeln!(out, "register {name} R{reg}")?;
        }
    }
    for (name, pc) in &program.labels {
        writeln!(out, "label {name} {pc}")?;
    }
    let lines: Vec<_> = assembly.lines().collect();
    for (pc, (word, loc)) in program.words.iter().zip(&program.locations).enumerate() {
        let origin = compiled.map_or(loc.line, |c| c.source_lines[pc]);
        let statement = lines[loc.line - 1].trim();
        writeln!(out, "row {word:016x} {origin} {statement}")?;
    }
    out.flush()
}

fn source_path(input: &Path) -> io::Result<PathBuf> {
    if !input.exists()
        && input.file_name() == Some(input.as_os_str())
        && input.extension().is_none()
    {
        let mut path = env::current_exe()?;
        path.set_file_name("stdlib");
        path.push(input);
        path.set_extension("asm");
        if path.is_file() {
            return Ok(path);
        }
    }
    Ok(input.to_owned())
}

fn same_file(source: &Path, output: &Path) -> io::Result<bool> {
    if !output.try_exists()? {
        return Ok(false);
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        let (a, b) = (fs::metadata(source)?, fs::metadata(output)?);
        Ok((a.dev(), a.ino()) == (b.dev(), b.ino()))
    }
    #[cfg(not(unix))]
    {
        Ok(source.canonicalize()? == output.canonicalize()?)
    }
}

fn run() -> Result<(), Box<dyn Error>> {
    let mut args = env::args_os().skip(1).peekable();
    let compile = args.peek().is_some_and(|s| s == "compile");
    if compile || args.peek().is_some_and(|s| s == "assemble") {
        args.next();
    }
    let mut input = None;
    let mut output = None;
    let mut report = false;
    let mut optimize = true;
    let mut text = false;
    let mut debug = false;
    while let Some(arg) = args.next() {
        if arg == "-h" || arg == "--help" {
            println!("{USAGE}");
            return Ok(());
        } else if compile && arg == "--report" {
            report = true;
        } else if compile && arg == "--no-opt" {
            optimize = false;
        } else if compile && arg == "-S" {
            text = true;
        } else if arg == "--debug-info" {
            debug = true;
        } else if arg == "-o" || arg == "--output" {
            if output.is_some() {
                return Err("duplicate output path".into());
            }
            output = Some(PathBuf::from(args.next().ok_or("expected output path")?));
        } else if input.is_some() || arg.to_string_lossy().starts_with('-') {
            return Err(USAGE.into());
        } else {
            input = Some(PathBuf::from(arg));
        }
    }
    let input = input.ok_or(USAGE)?;
    if debug && (text || output.is_some()) {
        return Err("--debug-info cannot be used with -S or -o".into());
    }
    let path = if compile { input } else { source_path(&input)? };
    let source = fs::read_to_string(&path).map_err(|e| format!("{}: {e}", path.display()))?;
    if let Some(output) = &output {
        if same_file(&path, output)? {
            return Err("output must differ from the source".into());
        }
        text |= output
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("asm"));
    }
    let program = if compile {
        let result =
            compile_source(&source, optimize).map_err(|e| format!("{}:{e}", path.display()))?;
        if report {
            eprintln!("{}", result.report);
        }
        if debug {
            debug_info(&result.program, &result.assembly, Some(&result))?;
            return Ok(());
        }
        if text || output.is_none() {
            if let Some(out) = output {
                fs::write(&out, result.assembly).map_err(|e| format!("{}: {e}", out.display()))?;
            } else {
                io::stdout().lock().write_all(result.assembly.as_bytes())?;
            }
            return Ok(());
        }
        result.program
    } else {
        assemble(&source).map_err(|e| format!("{}:{e}", path.display()))?
    };
    if debug {
        debug_info(&program, &source, None)?;
    } else if let Some(output) = output {
        fs::write(&output, program.image()).map_err(|e| format!("{}: {e}", output.display()))?;
    } else {
        let mut out = io::BufWriter::new(io::stdout().lock());
        let mut labels = program.labels.iter().peekable();
        for (pc, word) in program.words.iter().enumerate() {
            write!(out, "{pc:02x}  {word:016x}  ")?;
            let mut sep = "";
            while let Some((name, row)) = labels.peek() {
                if *row != pc {
                    break;
                }
                write!(out, "{sep}{name}")?;
                labels.next();
                sep = " ";
            }
            writeln!(out)?;
        }
        out.flush()?;
    }
    Ok(())
}

fn main() -> ExitCode {
    if let Err(err) = run() {
        eprintln!("pec: {err}");
        ExitCode::from(2)
    } else {
        ExitCode::SUCCESS
    }
}
