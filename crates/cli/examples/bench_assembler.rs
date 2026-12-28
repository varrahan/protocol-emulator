// SPDX-License-Identifier: Apache-2.0
//! In-process half of tools.benchmark_assembler. Read sources before starting
//! the clock and include parsing, validation, and byte serialization.
use std::hint::black_box;
use std::time::{Duration, Instant};

fn elapsed(sources: &[String], rounds: usize, build: fn(&str) -> Vec<u8>) -> Duration {
    let start = Instant::now();
    for _ in 0..rounds {
        for source in sources {
            black_box(build(black_box(source)));
        }
    }
    start.elapsed()
}

fn measure(sources: &[String], samples: usize, build: fn(&str) -> Vec<u8>) {
    let mut rounds = 1;
    while elapsed(sources, rounds, build) < Duration::from_millis(10) {
        rounds *= 2;
    }
    for _ in 0..samples {
        let ns = elapsed(sources, rounds, build).as_nanos() as f64 / rounds as f64;
        print!("{ns:.2} ");
    }
    println!();
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1).peekable();
    let build: fn(&str) -> Vec<u8> = if args.peek().is_some_and(|arg| arg == "--compile") {
        args.next();
        if args.peek().is_some_and(|arg| arg == "--no-opt") {
            args.next();
            |s| {
                pe_compiler::compile_source(s, false)
                    .unwrap()
                    .program
                    .image()
            }
        } else {
            |s| {
                pe_compiler::compile_source(s, true)
                    .unwrap()
                    .program
                    .image()
            }
        }
    } else {
        |s| pe_assembler::assemble(s).unwrap().image()
    };
    let samples = args
        .next()
        .ok_or("missing sample count")?
        .to_string_lossy()
        .parse()?;
    let sources = args
        .map(std::fs::read_to_string)
        .collect::<Result<Vec<_>, _>>()?;
    if sources.is_empty() {
        return Err("expected assembly files".into());
    }
    for source in &sources {
        measure(std::slice::from_ref(source), samples, build);
    }
    measure(&sources, samples, build);
    Ok(())
}
