// SPDX-License-Identifier: Apache-2.0
use crate::Site;

#[derive(Clone, Copy)]
pub(crate) struct Token<'a> {
    pub text: &'a str,
    pub site: Site,
}

pub(crate) fn identifier(s: &str) -> bool {
    s.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
}

// Keep unknown punctuation as tokens so an invalid operator cannot disappear.
pub(crate) fn tokens(source: &str) -> Vec<Token<'_>> {
    let mut out = Vec::new();
    let mut line = 0;
    for raw in source.lines() {
        line += 1;
        let mut rest = raw;
        while !rest.is_empty() {
            rest = rest.trim_start();
            if rest.is_empty() || rest.starts_with("//") {
                break;
            }
            let column = raw.len() - rest.len() + 1;
            let n = if let Some(body) = rest.strip_prefix('"') {
                // Tree leaves quote a single assembly instruction or predicate.
                body.find('"').map_or(rest.len(), |i| i + 2)
            } else if identifier(rest) {
                rest.bytes()
                    .take_while(|b| b.is_ascii_alphanumeric() || *b == b'_')
                    .count()
            } else if rest.starts_with(|c: char| c.is_ascii_digit()) {
                let (offset, base) = match rest.as_bytes() {
                    [b'0', b'x' | b'X', ..] => (2, 16),
                    [b'0', b'b' | b'B', ..] => (2, 2),
                    _ => (0, 10),
                };
                offset
                    + rest[offset..]
                        .bytes()
                        .take_while(|b| *b == b'_' || (*b as char).is_digit(base))
                        .count()
            } else if ["==", "!=", "&&", "=>", "+=", "^="]
                .iter()
                .any(|op| rest.starts_with(op))
            {
                2
            } else {
                rest.chars().next().unwrap().len_utf8()
            };
            let (text, tail) = rest.split_at(n);
            out.push(Token {
                text,
                site: Site { line, column },
            });
            rest = tail;
        }
    }
    out.push(Token {
        text: "<end>",
        site: Site {
            line: line + 1,
            column: 1,
        },
    });
    out
}
