//! System summary with the NEX OS logo.
use clap::Parser;
use nex_common::{disk_usage, exec, human_bytes, meminfo, os_release, style, validate};
use serde::Serialize;
use std::{fs, path::Path, time::Duration};

#[derive(Parser)]
#[command(version, about = "Show a summary of this NEX OS computer")]
struct Cli {
    /// Machine readable output
    #[arg(long)]
    json: bool,
    /// Omit the logo
    #[arg(long)]
    no_logo: bool,
}

const LOGO: [&str; 9] = [
    "██████  ████▄     ▄██",
    "██████  ██████  ▄████",
    "██████  ██████  █████",
    "██████  ██████▄ █████",
    "██████  ███████ █████",
    "██████  ▀██████ █████",
    "█████▀   ██████ █████",
    "███▀      █████ █████",
    "▀▀         ▀▀▀▀ ▀▀▀▀▀",
];

#[derive(Serialize, Debug)]
struct Info {
    os: String,
    kernel: String,
    cpu: String,
    memory: String,
    storage: String,
    uptime: String,
    desktop: String,
    shell: String,
    resolution: String,
}

fn read(p: &str) -> String {
    fs::read_to_string(p).unwrap_or_default()
}

fn cpu(text: &str) -> String {
    let model = text
        .lines()
        .find(|l| l.starts_with("model name"))
        .and_then(|l| l.split_once(':'))
        .map_or("unknown", |(_, v)| v.trim());
    let threads = text.lines().filter(|l| l.starts_with("processor")).count();
    format!("{model} ({threads} threads)")
}

fn uptime(text: &str) -> String {
    let secs = text.split('.').next().and_then(|s| s.trim().parse::<u64>().ok()).unwrap_or(0);
    let (d, h, m) = (secs / 86400, secs / 3600 % 24, secs / 60 % 60);
    match (d, h) {
        (0, 0) => format!("{m} min"),
        (0, _) => format!("{h} h {m} min"),
        _ => format!("{d} d {h} h {m} min"),
    }
}

/// Current mode of each connected output from `xrandr --current`.
fn xrandr_modes(text: &str) -> Vec<String> {
    text.lines()
        .filter(|l| l.contains(" connected"))
        .filter_map(|l| l.split_whitespace().find(|w| w.contains('x') && w.contains('+')))
        .filter_map(|w| w.split('+').next().map(str::to_string))
        .collect()
}

fn resolution() -> String {
    if std::env::var_os("DISPLAY").is_some() {
        if let Ok(o) = exec::capture("xrandr", &["--current"], Duration::from_secs(3)) {
            let m = xrandr_modes(&o.stdout);
            if !m.is_empty() {
                return m.join(", ");
            }
        }
    }
    let mut modes: Vec<String> = fs::read_dir("/sys/class/drm")
        .into_iter()
        .flatten()
        .flatten()
        .filter(|e| read(&e.path().join("status").to_string_lossy()).trim() == "connected")
        .filter_map(|e| read(&e.path().join("modes").to_string_lossy()).lines().next().map(str::to_string))
        .collect();
    modes.sort();
    if modes.is_empty() { "unknown".into() } else { modes.join(", ") }
}

fn collect() -> Info {
    let env = |k: &str| std::env::var(k).ok().filter(|v| !v.is_empty());
    let mem = read("/proc/meminfo");
    let total = meminfo(&mem, "MemTotal").unwrap_or(0);
    let used = total.saturating_sub(meminfo(&mem, "MemAvailable").unwrap_or(0));
    let release = read("/etc/os-release");
    Info {
        os: format!("{} {}", os_release(&release, "PRETTY_NAME").unwrap_or_else(|| "Linux".into()), std::env::consts::ARCH),
        kernel: read("/proc/sys/kernel/osrelease").trim().into(),
        cpu: cpu(&read("/proc/cpuinfo")),
        memory: format!("{} / {}", human_bytes(used), human_bytes(total)),
        storage: disk_usage(Path::new("/"))
            .map(|(t, a)| format!("{} / {}", human_bytes(t.saturating_sub(a)), human_bytes(t)))
            .unwrap_or_else(|_| "unknown".into()),
        uptime: uptime(&read("/proc/uptime")),
        desktop: env("XDG_CURRENT_DESKTOP").unwrap_or_else(|| "none (text console)".into()),
        shell: env("SHELL").and_then(|s| s.rsplit('/').next().map(str::to_string)).unwrap_or_else(|| "unknown".into()),
        resolution: resolution(),
    }
}

fn main() -> anyhow::Result<()> {
    let cli = Cli::parse();
    let i = collect();
    if cli.json {
        println!("{}", serde_json::to_string_pretty(&i)?);
        return Ok(());
    }
    let rows = [
        ("OS", &i.os), ("Kernel", &i.kernel), ("CPU", &i.cpu), ("Memory", &i.memory), ("Storage", &i.storage),
        ("Uptime", &i.uptime), ("Desktop", &i.desktop), ("Shell", &i.shell), ("Resolution", &i.resolution),
    ];
    println!();
    for (n, (label, value)) in rows.iter().enumerate() {
        if !cli.no_logo {
            print!("  {}   ", style::paint(if n < 5 { style::CYAN } else { style::EMERALD }, &format!("{:<21}", LOGO[n])));
        }
        println!("{} {}", style::paint(style::CYAN, &format!("{label:<11}")), validate::printable(value));
    }
    println!();
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn logo_lines_share_a_width() {
        assert!(LOGO.iter().all(|l| l.chars().count() == 21));
    }
    #[test]
    fn formats_uptime() {
        assert_eq!(uptime("59.1 3"), "0 min");
        assert_eq!(uptime("90061.5 1"), "1 d 1 h 1 min");
        assert_eq!(uptime("junk"), "0 min");
    }
    #[test]
    fn parses_cpu_and_xrandr() {
        assert_eq!(cpu("processor : 0\nmodel name : X 9\nprocessor : 1\n"), "X 9 (2 threads)");
        assert_eq!(cpu(""), "unknown (0 threads)");
        let t = "eDP-1 connected primary 1920x1080+0+0 (normal) 344mm\nHDMI-1 disconnected (normal)\nDP-1 connected (normal)";
        assert_eq!(xrandr_modes(t), ["1920x1080"]);
    }
}
