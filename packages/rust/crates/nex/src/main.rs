//! `nex <tool> [args]` - replaces itself with the matching `nex-*` program.
use std::{os::unix::process::CommandExt, process::{Command, ExitCode}};

const TOOLS: [(&str, &str, &str); 12] = [
    ("fetch", "nex-fetch", "show a system summary"),
    ("doctor", "nex-doctor", "check system health (read-only)"),
    ("update", "nex-update", "review and install updates"),
    ("backup", "nex-backup", "create and restore system restore points"),
    ("agent", "nex-agent", "talk to NEX Assistant (Hermes Agent)"),
    ("settings", "nex-settings", "change NEX OS settings"),
    ("hwinfo", "nex-hwinfo", "show low-level hardware details"),
    ("gpu", "nex-gpu", "show graphics cards and manage drivers"),
    ("desktop", "nex-desktop", "add or choose another desktop"),
    ("boot", "nex-boot", "check and repair the start menu next to Windows"),
    ("control", "nex-control", "open NEX Control Center"),
    ("check", "nex-check", "try the hardware of this laptop and write a report"),
];

fn resolve(name: &str) -> Option<&'static str> {
    TOOLS.iter().find(|t| t.0 == name).map(|t| t.1)
}

fn usage() {
    println!("NEX OS {}\n\nUsage: nex <command> [options]\n", env!("CARGO_PKG_VERSION"));
    for (name, _, help) in TOOLS {
        println!("  {name:<10} {help}");
    }
    println!("\nRun 'nex <command> --help' for details.");
}

fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let Some(first) = args.next() else {
        usage();
        return ExitCode::SUCCESS;
    };
    match first.to_str() {
        Some("-h" | "--help" | "help") => usage(),
        Some("-V" | "--version") => println!("nex {}", env!("CARGO_PKG_VERSION")),
        Some(name) if resolve(name).is_some() => {
            let bin = resolve(name).unwrap_or_default();
            // exec only returns on failure
            let e = Command::new(bin).args(args).exec();
            eprintln!("nex: cannot run {bin}: {e}");
            return ExitCode::from(127);
        }
        _ => {
            eprintln!("nex: unknown command {first:?}. Try 'nex --help'.");
            return ExitCode::from(2);
        }
    }
    ExitCode::SUCCESS
}

#[cfg(test)]
mod tests {
    #[test]
    fn only_known_tools_resolve() {
        assert_eq!(super::resolve("fetch"), Some("nex-fetch"));
        assert_eq!(super::resolve("rm"), None);
        assert_eq!(super::resolve("nex-fetch"), None);
    }
}
