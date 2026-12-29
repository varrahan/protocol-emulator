// SPDX-License-Identifier: Apache-2.0
//! Exhaust the immediate field using the public compiler and emitted words.
use pe_compiler::compile_source;

fn events(words: &[u64]) -> Vec<(u64, u64)> {
    let mut t = 0;
    let mut edges = Vec::new();
    for (i, &word) in words.iter().enumerate() {
        // No alternate paths in this program. Every hit falls through,
        // every timed miss stays on its row, and the final hit loops.
        assert_eq!(word >> 56, ((i + 1) % words.len()) as u64);
        let ticks = match (word >> 44) & 15 {
            0 => 1,
            2 => {
                assert_eq!((word >> 48) & 255, i as u64);
                1 + ((word >> 28) & 65535)
            }
            _ => panic!("unexpected predicate"),
        };
        t += ticks;
        let action = word & 0x0fff_ffff;
        if action != 0 {
            edges.push((t, action));
        }
    }
    edges
}

#[test]
fn every_delay_preserves_pin_events() {
    for n in 1..=65536 {
        let src = format!(
            "protocol P {{ clock 60MHz; output A=P2; loop {{
                           delay {n}cycles; A=HIGH; A=LOW; }} }}"
        );
        let plain = compile_source(&src, false).unwrap();
        let opt = compile_source(&src, true).unwrap();
        let reference = events(&plain.program.words);
        assert_eq!(reference[1].0, n + 2);
        assert_eq!(reference, events(&opt.program.words));
        assert_eq!(opt.report.fused, usize::from(n < 65536));
    }
}
