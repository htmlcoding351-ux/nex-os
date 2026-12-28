//! Input validation shared by the tools.
use anyhow::{bail, Result};

/// Debian package names: at least two of `[a-z0-9+.-]`, starting alphanumeric.
pub fn package_name(name: &str) -> Result<&str> {
    let mut c = name.chars();
    let ok = name.len() >= 2
        && name.len() <= 128
        && c.next().is_some_and(|f| f.is_ascii_lowercase() || f.is_ascii_digit())
        && c.all(|x| x.is_ascii_lowercase() || x.is_ascii_digit() || "+.-".contains(x));
    if ok { Ok(name) } else { bail!("invalid package name: {name:?}") }
}

/// Short identifiers such as model or provider names.
pub fn identifier(value: &str) -> Result<&str> {
    let ok = !value.is_empty()
        && value.len() <= 128
        && !value.starts_with('-')
        && value.chars().all(|c| c.is_ascii_alphanumeric() || "._-/:@".contains(c));
    if ok { Ok(value) } else { bail!("invalid identifier: {value:?}") }
}

/// Replace control characters so untrusted text cannot drive the terminal.
/// Newlines and tabs survive; bidirectional overrides do not.
pub fn printable(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            '\n' | '\t' => c,
            '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}' | '\u{200b}'..='\u{200f}' => '\u{fffd}',
            c if c.is_control() => '\u{fffd}',
            c => c,
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn package_names() {
        assert!(package_name("libstdc++6").is_ok());
        for bad in ["", "a", "-rf", "Foo", "a;rm", "a b"] {
            assert!(package_name(bad).is_err(), "{bad}");
        }
    }
    #[test]
    fn identifiers() {
        assert!(identifier("anthropic/claude-sonnet-4").is_ok());
        for bad in ["", "--yolo", "a b", "x;y", "$(id)"] {
            assert!(identifier(bad).is_err(), "{bad}");
        }
    }
    #[test]
    fn strips_terminal_escapes() {
        assert_eq!(printable("a\x1b[2Jb\n"), "a\u{fffd}[2Jb\n");
        assert_eq!(printable("rm \u{202e}x"), "rm \u{fffd}x");
    }
}
