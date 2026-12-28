//! ANSI styling that respects `NO_COLOR` and non-terminal output.
use std::io::IsTerminal;

pub const CYAN: &str = "38;2;0;229;255";
pub const EMERALD: &str = "38;2;0;255;170";
pub const PURPLE: &str = "38;2;139;92;246";
pub const YELLOW: &str = "33";
pub const RED: &str = "31;1";
pub const DIM: &str = "2";
pub const BOLD: &str = "1";

pub fn enabled() -> bool {
    std::env::var_os("NO_COLOR").is_none_or(|v| v.is_empty()) && std::io::stdout().is_terminal()
}

pub fn paint(code: &str, text: &str) -> String {
    if enabled() { format!("\x1b[{code}m{text}\x1b[0m") } else { text.to_string() }
}

/// Ask a yes/no question on the terminal. Anything but an explicit yes is a no,
/// and a missing terminal is always a no.
pub fn confirm(question: &str) -> bool {
    use std::io::Write;
    if !std::io::stdin().is_terminal() {
        eprintln!("{question} -> no (an interactive terminal is required to approve)");
        return false;
    }
    print!("{question} [y/N] ");
    let _ = std::io::stdout().flush();
    let mut line = String::new();
    std::io::stdin().read_line(&mut line).is_ok() && matches!(line.trim().to_lowercase().as_str(), "y" | "yes" | "ya")
}
