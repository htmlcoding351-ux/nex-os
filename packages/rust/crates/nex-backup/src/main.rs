//! Create, list and restore restore points of the system.
//!
//! Timeshift does the work. This tool picks safe options, checks the free space,
//! keeps the number of automatic restore points small and asks before a restore.
//! Personal files in /home are never part of a restore point.
use anyhow::{bail, Context, Result};
use clap::{Parser, Subcommand};
use nex_common::{exec, human_bytes, i18n::{is_indonesian, tr}, is_root, style};
use std::{
    io::{IsTerminal, Read, Write},
    os::unix::process::CommandExt,
    path::Path,
    process::{Command, ExitCode, Stdio},
    time::{Duration, Instant},
};

const CONFIG: &str = "/etc/timeshift/timeshift.json";
const BEFORE_UPDATE: &str = "Before NEX Update";
/// Restore points made by NEX Update that are kept; the user's own are never removed.
const KEEP: usize = 3;
/// Space that must stay free after a restore point was made.
const RESERVE: u64 = 3 << 30;

#[derive(Parser)]
#[command(version, about = "Create and restore system restore points")]
struct Cli {
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Show the restore points
    List,
    /// Create a restore point of the system, without personal files
    Create {
        /// Description shown in the list
        #[arg(long, default_value = "Manual")]
        comment: String,
        /// Used by nex update: also removes older automatic restore points
        #[arg(long, hide = true)]
        before_update: bool,
    },
    /// Return the system to a restore point and restart
    Restore {
        /// Name from 'nex backup list'. Default: the newest one
        name: Option<String>,
    },
    /// Delete one restore point
    Delete { name: String },
}

#[derive(Debug, PartialEq, Clone)]
struct Point {
    name: String,
    comment: String,
}

/// Timeshift names restore points after their time: 2026-12-29_10-15-00.
fn valid_name(s: &str) -> bool {
    s.len() == 19
        && s.bytes().enumerate().all(|(i, b)| match i {
            4 | 7 | 13 | 16 => b == b'-',
            10 => b == b'_',
            _ => b.is_ascii_digit(),
        })
}

/// Parse `timeshift --list`: `0    >  2026-12-29_10-15-00  O     Before NEX Update`.
fn parse_list(text: &str) -> Vec<Point> {
    let mut points: Vec<Point> = text
        .lines()
        .filter_map(|l| {
            let mut words = l.split_whitespace();
            let name = words.by_ref().take(3).find(|w| valid_name(w))?.to_string();
            let mut rest = words.peekable();
            // The tag column holds single letters and may be empty.
            while rest.peek().is_some_and(|w| w.len() == 1 && "OBHDWM".contains(*w)) {
                rest.next();
            }
            Some(Point { name, comment: rest.collect::<Vec<_>>().join(" ") })
        })
        .collect();
    points.sort_by(|a, b| a.name.cmp(&b.name));
    points
}

/// Automatic restore points that may go, oldest first.
fn surplus(points: &[Point]) -> &[Point] {
    // The caller passes automatic points only, sorted by time.
    &points[..points.len().saturating_sub(KEEP)]
}

/// Whether Timeshift already knows where to store restore points.
fn configured(json: &str) -> bool {
    json.lines().any(|l| {
        let mut kv = l.trim().trim_end_matches(',').splitn(2, ':').map(|p| p.trim().trim_matches('"'));
        kv.next() == Some("backup_device_uuid") && kv.next().is_some_and(|v| !v.is_empty())
    })
}

fn is_live() -> bool {
    std::fs::read_to_string("/proc/cmdline").is_ok_and(|c| c.split_whitespace().any(|w| w == "boot=live"))
}

/// Start again with administrator rights. Returns only if that failed.
fn become_root() -> Result<()> {
    if is_root() {
        return Ok(());
    }
    let me = std::env::current_exe()?;
    let tool = if std::io::stdin().is_terminal() && exec::which("sudo").is_some() { "sudo" } else { "pkexec" };
    let mut c = Command::new(tool);
    if tool == "sudo" {
        c.arg("--preserve-env=LANG,LANGUAGE");
    }
    Err(c.arg(me).args(std::env::args_os().skip(1)).exec()).with_context(|| format!("cannot start {tool}"))
}

fn root_device() -> Result<String> {
    let o = exec::capture("findmnt", &["-no", "SOURCE", "/"], Duration::from_secs(10))?;
    // btrfs adds the subvolume: /dev/sda2[/@]
    let dev = o.stdout.trim().split('[').next().unwrap_or("").to_string();
    if !dev.starts_with("/dev/") {
        bail!("{}: {dev:?}", tr("the system is not on a normal disk", "sistem tidak berada di disk biasa"));
    }
    Ok(dev)
}

fn points() -> Result<Vec<Point>> {
    if !configured(&std::fs::read_to_string(CONFIG).unwrap_or_default()) {
        return Ok(Vec::new());
    }
    let o = exec::capture("timeshift", &["--list", "--scripted"], Duration::from_secs(120))?;
    Ok(parse_list(&o.stdout))
}

/// Bytes the first restore point needs: everything on the system disk but personal files.
fn system_size() -> Result<u64> {
    let o = exec::capture(
        "du",
        &["-sxk", "--exclude=/home", "--exclude=/root", "--exclude=/timeshift", "--exclude=/tmp", "--exclude=/var/tmp", "--exclude=/swapfile", "/"],
        Duration::from_secs(600),
    )?;
    let kib: u64 = o.stdout.split_whitespace().next().and_then(|n| n.parse().ok()).context("cannot measure the system")?;
    Ok(kib * 1024)
}

/// Run Timeshift with a running clock instead of its own output, which is shown only on failure.
fn timeshift(args: &[&str]) -> Result<()> {
    let mut child = Command::new("timeshift").args(args).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::inherit()).spawn()
        .context("cannot start timeshift")?;
    let mut out = child.stdout.take().context("no stdout")?;
    let reader = std::thread::spawn(move || {
        let mut v = Vec::new();
        let _ = out.read_to_end(&mut v);
        String::from_utf8_lossy(&v).into_owned()
    });
    let (start, shown) = (Instant::now(), std::io::stdout().is_terminal());
    let status = loop {
        if let Some(s) = child.try_wait()? {
            break s;
        }
        if shown {
            let t = start.elapsed().as_secs();
            print!("\r  {}:{:02} ", t / 60, t % 60);
            let _ = std::io::stdout().flush();
        }
        std::thread::sleep(Duration::from_millis(500));
    };
    if shown {
        print!("\r          \r");
    }
    if !status.success() {
        let text = nex_common::validate::printable(&reader.join().unwrap_or_default());
        let lines: Vec<&str> = text.lines().filter(|l| !l.contains("% complete") && !l.trim().is_empty()).collect();
        bail!("Timeshift ({status}):\n{}\nLog: /var/log/timeshift", lines[lines.len().saturating_sub(8)..].join("\n"));
    }
    Ok(())
}

fn create(comment: &str, automatic: bool) -> Result<()> {
    let old = points()?;
    // Later restore points share unchanged files with the previous one.
    let need = RESERVE + if old.is_empty() { system_size()? } else { 0 };
    let (_, free) = nex_common::disk_usage(Path::new("/"))?;
    if free < need {
        bail!("{}: {} < {}", tr("not enough free disk space for a restore point", "ruang disk tidak cukup untuk titik pulih"), human_bytes(free), human_bytes(need));
    }
    println!("{}", tr("Creating a restore point. This can take a few minutes.", "Membuat titik pulih. Ini bisa makan beberapa menit."));
    let device = root_device()?;
    // No --tags: Timeshift 24.06 rejects "O", although it is the default and documented.
    let mut args = vec!["--create", "--scripted", "--quiet", "--comments", comment];
    if !configured(&std::fs::read_to_string(CONFIG).unwrap_or_default()) {
        args.extend(["--rsync", "--snapshot-device", &device]);
    }
    timeshift(&args)?;
    let now = points()?;
    let Some(new) = now.iter().rev().find(|p| !old.contains(p)) else {
        bail!("{}", tr("Timeshift reported success, but there is no new restore point", "Timeshift melaporkan berhasil, tetapi titik pulihnya tidak ada"));
    };
    println!("{} {}", style::paint(style::EMERALD, tr("Restore point is ready:", "Titik pulih siap:")), new.name);
    if automatic {
        let auto: Vec<Point> = now.iter().filter(|p| p.comment == BEFORE_UPDATE).cloned().collect();
        for p in surplus(&auto) {
            timeshift(&["--delete", "--scripted", "--quiet", "--snapshot", &p.name])?;
        }
    }
    Ok(())
}

/// The disk that holds the boot loader, for computers with Legacy BIOS.
fn bios_disk(device: &str) -> Result<Option<String>> {
    if Path::new("/sys/firmware/efi").is_dir() {
        return Ok(None);
    }
    let o = exec::capture("lsblk", &["-srnpo", "NAME,TYPE", device], Duration::from_secs(10))?;
    let disk = o.stdout.lines().filter_map(|l| l.split_once(' ')).find(|(_, t)| t.trim() == "disk").map(|(n, _)| n.to_string());
    Ok(Some(disk.context("cannot find the disk with the boot loader")?))
}

fn restore(name: Option<&str>) -> Result<()> {
    let all = points()?;
    let point = match name {
        Some(n) => all.iter().find(|p| p.name == n),
        None => all.last(),
    };
    let Some(p) = point else {
        bail!("{}", tr("no such restore point. See: nex backup list", "titik pulih itu tidak ada. Lihat: nex backup list"));
    };
    println!("{}  {}  {}", tr("Restore point:", "Titik pulih:"), style::paint(style::CYAN, &p.name), p.comment);
    println!("{}", tr(
        "Programs and system settings return to that moment. Programs installed later are removed.\n\
         Files in your home folder stay as they are. Databases and other data in /var also go back.\n\
         The computer restarts by itself. Save your work and keep it plugged in.",
        "Program dan setelan sistem kembali ke saat itu. Program yang dipasang setelahnya dihapus.\n\
         Berkas di folder home tidak berubah. Database dan data lain di /var ikut kembali.\n\
         Komputer akan restart sendiri. Simpan pekerjaanmu dan pasang charger.",
    ));
    if !style::confirm(tr("Restore the system now?", "Pulihkan sistem sekarang?")) {
        println!("{}", tr("Nothing was changed.", "Tidak ada yang diubah."));
        return Ok(());
    }
    log::info!("approved: restore {}", p.name);
    let device = root_device()?;
    let disk = bios_disk(&device)?;
    let mut args = vec!["--restore", "--scripted", "--yes", "--snapshot", &p.name, "--target", &device];
    match &disk {
        Some(d) => args.extend(["--grub-device", d]),
        None => args.push("--skip-grub"), // the signed UEFI loader does not depend on /boot/grub modules
    }
    timeshift(&args)
}

fn run(cli: &Cli) -> Result<()> {
    if is_live() {
        bail!("{}", tr("restore points work on an installed system, not in live mode. To repair a system that does not start, open Timeshift here",
            "titik pulih bekerja di sistem terpasang, bukan mode live. Untuk memperbaiki sistem yang tidak bisa menyala, buka Timeshift di sini"));
    }
    if exec::which("timeshift").is_none() {
        bail!("{}", tr("Timeshift is not installed. Install it with: sudo apt install timeshift", "Timeshift belum terpasang. Pasang dengan: sudo apt install timeshift"));
    }
    if let Cmd::Restore { name: Some(n) } | Cmd::Delete { name: n } = &cli.cmd {
        if !valid_name(n) {
            bail!("{}: {n:?}", tr("not a restore point name", "bukan nama titik pulih"));
        }
    }
    become_root()?;
    match &cli.cmd {
        Cmd::List => {
            let all = points()?;
            if all.is_empty() {
                println!("{}", tr("There are no restore points yet. Create one with: nex backup create", "Belum ada titik pulih. Buat dengan: nex backup create"));
            }
            for p in all {
                let c = match p.comment.as_str() {
                    BEFORE_UPDATE if is_indonesian() => "Sebelum NEX Update",
                    c => c,
                };
                println!("  {}  {c}", style::paint(style::CYAN, &p.name));
            }
            Ok(())
        }
        Cmd::Create { comment, before_update } => {
            let comment: String = nex_common::validate::printable(if *before_update { BEFORE_UPDATE } else { comment }).chars().take(80).collect();
            create(&comment, *before_update)
        }
        Cmd::Restore { name } => restore(name.as_deref()),
        Cmd::Delete { name } => {
            if !points()?.iter().any(|p| &p.name == name) {
                bail!("{}", tr("no such restore point. See: nex backup list", "titik pulih itu tidak ada. Lihat: nex backup list"));
            }
            if !style::confirm(&format!("{} {name}?", tr("Delete restore point", "Hapus titik pulih"))) {
                println!("{}", tr("Nothing was changed.", "Tidak ada yang diubah."));
                return Ok(());
            }
            timeshift(&["--delete", "--scripted", "--quiet", "--snapshot", name])
        }
    }
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    nex_common::logging::init("nex-backup", false);
    match run(&cli) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("nex-backup: {e:#}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_the_list() {
        let t = "Mounted '/dev/vda1' at '/run/timeshift/1/backup'\nDevice : /dev/vda1\nStatus : OK\n2 snapshots, 9.1 GB free\n\nNum     Name                 Tags  Description  \n-----\n0    >  2026-12-29_10-15-00  O     Before NEX Update\n1    >  2026-12-28_09-00-00  O D   \n";
        let p = parse_list(t);
        assert_eq!(p.len(), 2);
        assert_eq!(p[0], Point { name: "2026-12-28_09-00-00".into(), comment: String::new() });
        assert_eq!(p[1].comment, BEFORE_UPDATE);
    }
    #[test]
    fn names_are_strict() {
        assert!(valid_name("2026-12-29_10-15-00"));
        for bad in ["", "../../etc", "2026-12-29 10-15-00", "2026-12-29_10-15-0x", "2026-12-29_10-15-000"] {
            assert!(!valid_name(bad), "{bad}");
        }
    }
    #[test]
    fn keeps_the_newest() {
        let v: Vec<Point> = (0..5).map(|i| Point { name: i.to_string(), comment: String::new() }).collect();
        assert_eq!(surplus(&v).iter().map(|p| p.name.as_str()).collect::<Vec<_>>(), ["0", "1"]);
        assert!(surplus(&v[..2]).is_empty());
    }
    #[test]
    fn reads_the_configuration() {
        assert!(!configured("{\n  \"backup_device_uuid\" : \"\",\n}"));
        assert!(configured("{\n  \"backup_device_uuid\" : \"ab-12\",\n}"));
        assert!(!configured(""));
    }
}
