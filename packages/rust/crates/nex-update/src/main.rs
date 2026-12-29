//! Review, confirm and install APT updates.
//!
//! APT does all package work; this tool only adds a readable preview, an explicit
//! confirmation, a progress line and a log. Repository signatures stay under APT's control.
use anyhow::{bail, Context, Result};
use clap::Parser;
use nex_common::{exec, i18n::{is_indonesian, tr}, is_root, paths, style, validate};
use std::{
    fs::File,
    io::{BufRead, BufReader, IsTerminal, Read, Write},
    os::unix::fs::OpenOptionsExt,
    process::{Command, ExitCode, Stdio},
    time::Duration,
};

#[derive(Parser)]
#[command(version, about = "Review and install NEX OS updates")]
struct Cli {
    /// Only list what would change
    #[arg(long)]
    check: bool,
    /// Use the existing package lists instead of refreshing them
    #[arg(long)]
    no_refresh: bool,
    /// Install without asking. Refused when packages would be removed
    #[arg(short, long)]
    yes: bool,
    /// Do not create a restore point first
    #[arg(long)]
    no_backup: bool,
    #[arg(short, long)]
    verbose: bool,
}

#[derive(Debug, PartialEq)]
struct Change {
    name: String,
    from: Option<String>,
    to: String,
    security: bool,
}

#[derive(Debug, Default, PartialEq)]
struct Plan {
    install: Vec<Change>,
    remove: Vec<String>,
}

/// Parse `apt-get -s dist-upgrade`, e.g. `Inst bash [5.2-1] (5.2-2 Debian:13/stable [amd64])`.
fn parse_plan(text: &str) -> Plan {
    let mut plan = Plan::default();
    for line in text.lines() {
        if let Some(rest) = line.strip_prefix("Inst ") {
            let Some((name, rest)) = rest.split_once(' ') else { continue };
            let Some((before, origin)) = rest.split_once('(') else { continue };
            let from = before.trim().strip_prefix('[').and_then(|s| s.split(']').next()).map(str::to_string);
            let to = origin.split_whitespace().next().unwrap_or("?").to_string();
            if validate::package_name(name.split(':').next().unwrap_or("")).is_ok() {
                plan.install.push(Change { name: name.into(), from, to, security: origin.to_lowercase().contains("security") });
            }
        } else if let Some(rest) = line.strip_prefix("Remv ") {
            plan.remove.extend(rest.split_whitespace().next().map(str::to_string));
        }
    }
    plan
}

/// Parse an APT status line: `pmstatus:bash:42.5:Installing bash` or `dlstatus:1:10.0:Downloading`.
fn parse_status(line: &str) -> Option<(f32, String)> {
    let mut f = line.splitn(4, ':');
    let kind = f.next()?;
    if !matches!(kind, "pmstatus" | "dlstatus") {
        return None;
    }
    let _ = f.next()?;
    let pct: f32 = f.next()?.trim().parse().ok()?;
    // Downloads fill the first half of the bar and installation the second.
    let total = if kind == "dlstatus" { pct / 2.0 } else { 50.0 + pct / 2.0 };
    Some((total.clamp(0.0, 100.0), f.next().unwrap_or("").trim().to_string()))
}

fn draw(pct: f32, text: &str) {
    if !std::io::stdout().is_terminal() {
        return;
    }
    let full = (pct / 100.0 * 28.0).round() as usize;
    let text: String = validate::printable(text).chars().take(38).collect();
    print!("\r{}{} {pct:3.0}% {text:<38}", style::paint(style::CYAN, &"━".repeat(full)), style::paint(style::DIM, &"━".repeat(28 - full)));
    let _ = std::io::stdout().flush();
}

/// Run `apt-get <args>` with administrator rights, showing progress and logging everything.
fn apt(args: &[&str], log: &mut File) -> Result<()> {
    let base = ["env", "DEBIAN_FRONTEND=noninteractive", "LC_ALL=C.UTF-8", "apt-get", "-o", "APT::Status-Fd=2", "-o", "DPkg::Lock::Timeout=60"];
    let mut argv: Vec<&str> = Vec::new();
    if !is_root() {
        if std::io::stdin().is_terminal() && exec::which("sudo").is_some() {
            // Ask for the password now, while the terminal is still free of progress output.
            if !Command::new("sudo").arg("-v").status()?.success() {
                bail!("administrator access was not granted");
            }
            argv.push("sudo");
        } else {
            argv.push("pkexec");
        }
    }
    argv.extend(base);
    argv.extend(args);
    writeln!(log, "\n$ {}", argv.join(" "))?;
    let mut child = Command::new(argv[0]).args(&argv[1..]).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn()
        .with_context(|| format!("cannot start {}", argv[0]))?;
    let mut out = child.stdout.take().context("no stdout")?;
    let err = child.stderr.take().context("no stderr")?;
    let mut out_log = log.try_clone()?;
    let copier = std::thread::spawn(move || {
        let mut buf = [0u8; 8192];
        while let Ok(n) = out.read(&mut buf) {
            if n == 0 || out_log.write_all(&buf[..n]).is_err() { break; }
        }
    });
    let mut problems = Vec::new();
    for line in BufReader::new(err).split(b'\n') {
        let line = String::from_utf8_lossy(&line?).into_owned();
        writeln!(log, "{line}")?;
        if let Some((pct, msg)) = parse_status(&line) {
            draw(pct, &msg);
        } else if line.starts_with("E:") || line.starts_with("pmerror:") {
            problems.push(line);
        }
    }
    let status = child.wait()?;
    let _ = copier.join();
    if std::io::stdout().is_terminal() { println!(); }
    if status.success() {
        return Ok(());
    }
    let hint = match problems.iter().map(String::as_str).collect::<String>() {
        p if p.contains("dpkg --configure") => "\nFix: sudo dpkg --configure -a",
        p if p.contains("lock") => "\nAnother package tool is running. Wait for it to finish, then try again.",
        p if p.contains("Failed to fetch") => "\nCheck the network connection, then try again.",
        _ => "",
    };
    bail!("apt-get failed ({status})\n{}{hint}", validate::printable(&problems.join("\n")))
}

fn show(plan: &Plan) {
    for c in &plan.install {
        let tag = if c.security { style::paint(style::YELLOW, tr(" security", " keamanan")) } else { String::new() };
        println!("  {} {} -> {}{tag}", style::paint(style::CYAN, &format!("{:<32}", c.name)), c.from.as_deref().unwrap_or(tr("new", "baru")), c.to);
    }
    for r in &plan.remove {
        println!("  {} {}", style::paint(style::RED, &format!("{r:<32}")), tr("will be REMOVED", "akan DIHAPUS"));
    }
}

/// Create a restore point. True when there is one, or when none can exist here.
fn backup() -> bool {
    let live = std::fs::read_to_string("/proc/cmdline").is_ok_and(|c| c.contains("boot=live"));
    if live || exec::which("timeshift").is_none() {
        return true;
    }
    Command::new("nex-backup").args(["create", "--before-update"]).status().is_ok_and(|s| s.success())
}

fn run(cli: &Cli) -> Result<ExitCode> {
    let dir = paths::state_dir();
    paths::ensure_private_dir(&dir)?;
    let log_path = dir.join(format!("update-{}.log", paths::now()));
    let mut log = std::fs::OpenOptions::new().create(true).append(true).mode(0o600).open(&log_path)?;
    if !cli.no_refresh && !cli.check {
        println!("{}", tr("Refreshing package lists", "Memperbarui daftar paket"));
        // One unreachable repository must not hold back updates from the others.
        if let Err(e) = apt(&["update"], &mut log) {
            eprintln!("{} {}:\n{e:#}\n", style::paint(style::YELLOW, "!"), tr("some package lists could not be refreshed", "sebagian daftar paket tidak bisa diperbarui"));
        }
    }
    let sim = exec::capture("apt-get", &["-s", "-o", "Debug::NoLocking=1", "dist-upgrade"], Duration::from_secs(120))?;
    if !sim.ok() {
        bail!("cannot work out the update:\n{}\nRun 'nex doctor' for advice.", sim.stderr.trim());
    }
    let plan = parse_plan(&sim.stdout);
    if plan.install.is_empty() && plan.remove.is_empty() {
        println!("{}", tr("NEX OS is up to date.", "NEX OS sudah versi terbaru."));
        return Ok(ExitCode::SUCCESS);
    }
    show(&plan);
    let (i, r) = (plan.install.len(), plan.remove.len());
    if is_indonesian() {
        println!("\n{i} dipasang atau diperbarui, {r} dihapus.");
    } else {
        println!("\n{i} to install or upgrade, {r} to remove.");
    }
    if cli.check {
        return Ok(ExitCode::SUCCESS);
    }
    if cli.yes && !plan.remove.is_empty() {
        bail!("packages would be removed; run without --yes to review and approve this");
    }
    if !cli.yes && !style::confirm(tr("Install these changes?", "Pasang perubahan ini?")) {
        println!("{}", tr("Nothing was changed.", "Tidak ada yang diubah."));
        return Ok(ExitCode::SUCCESS);
    }
    log::info!("approved: {} upgrades, {} removals", plan.install.len(), plan.remove.len());
    if !cli.no_backup && !backup() {
        if cli.yes {
            bail!("no restore point could be made; add --no-backup to update without one");
        }
        if !style::confirm(tr("Update without a restore point?", "Update tanpa titik pulih?")) {
            println!("{}", tr("Nothing was changed.", "Tidak ada yang diubah."));
            return Ok(ExitCode::SUCCESS);
        }
    }
    // Keep locally edited configuration files; new defaults are saved as *.dpkg-dist.
    let mut args = vec!["-y", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold"];
    if plan.remove.is_empty() {
        args.push("--no-remove"); // the preview showed no removals, so APT may not add any
    }
    args.push("dist-upgrade");
    apt(&args, &mut log).with_context(|| format!("update failed; full log: {}", log_path.display()))?;
    println!("{} {}", tr("Update finished. Log:", "Update selesai. Log:"), log_path.display());
    if std::path::Path::new("/run/reboot-required").exists() || plan.install.iter().any(|c| c.name.starts_with("linux-image")) {
        println!("{}", tr("Restart the computer to finish updating.", "Restart komputer untuk menyelesaikan update."));
    }
    Ok(ExitCode::SUCCESS)
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    nex_common::logging::init("nex-update", cli.verbose);
    run(&cli).unwrap_or_else(|e| {
        log::debug!("{e:#}");
        eprintln!("nex-update: {e:#}");
        ExitCode::FAILURE
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_simulation() {
        let t = "NOTE: This is only a simulation!\nRemv old-lib [1.0]\nInst bash [5.2-1] (5.2-2 Debian:13.8/stable [amd64])\nInst openssl [3.5-1] (3.5-2 Debian-Security:13/stable-security [amd64]) []\nInst fresh:amd64 (1.0 Debian:13/stable [amd64])\nConf bash (5.2-2 Debian:13.8/stable [amd64])\nInst -evil (1 x)\n";
        let p = parse_plan(t);
        assert_eq!(p.remove, ["old-lib"]);
        assert_eq!(p.install.len(), 3);
        assert_eq!(p.install[0], Change { name: "bash".into(), from: Some("5.2-1".into()), to: "5.2-2".into(), security: false });
        assert!(p.install[1].security);
        assert_eq!(p.install[2].from, None);
    }
    #[test]
    fn parses_status_lines() {
        assert_eq!(parse_status("dlstatus:1:50.0:Retrieving file 1 of 2"), Some((25.0, "Retrieving file 1 of 2".into())));
        assert_eq!(parse_status("pmstatus:bash:100.0:Installed bash: ok"), Some((100.0, "Installed bash: ok".into())));
        assert_eq!(parse_status("E: something"), None);
        assert_eq!(parse_status("pmstatus:x:nan-ish:?"), None);
    }
}
