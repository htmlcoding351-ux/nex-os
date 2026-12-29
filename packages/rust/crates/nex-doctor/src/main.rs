//! Read-only health checks. Never changes the system and never needs root.
use clap::Parser;
use nex_common::{disk_usage, exec, human_bytes, i18n::tr, meminfo, style};
use serde::Serialize;
use std::{fs, net::ToSocketAddrs, path::Path, process::ExitCode, sync::mpsc, time::Duration};

#[derive(Parser)]
#[command(version, about = "Check disk, memory, network, packages and services",
          after_help = "Exit status: 0 healthy, 1 warnings, 2 failures.")]
struct Cli {
    /// Machine readable output
    #[arg(long)]
    json: bool,
    /// Skip checks that use the network
    #[arg(long)]
    offline: bool,
    /// Check only the protections: firewall, updates, encryption, screen lock
    #[arg(long)]
    security: bool,
}

#[derive(Serialize, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Debug)]
#[serde(rename_all = "lowercase")]
enum Level {
    Ok,
    Skipped,
    Warning,
    Failure,
}

#[derive(Serialize, Debug)]
struct Check {
    name: &'static str,
    level: Level,
    detail: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    fix: Option<&'static str>,
}

fn check(name: &'static str, level: Level, detail: impl Into<String>, fix: Option<&'static str>) -> Check {
    Check { name, level, detail: detail.into(), fix: if level >= Level::Warning { fix } else { None } }
}

/// Level for a resource given the percentage still free.
fn free_level(free: u64, total: u64, warn: u64, fail: u64) -> Level {
    match (free as u128 * 100).checked_div(total as u128) {
        None => Level::Skipped,
        Some(p) if p < fail as u128 => Level::Failure,
        Some(p) if p < warn as u128 => Level::Warning,
        Some(_) => Level::Ok,
    }
}

fn disks() -> Vec<Check> {
    let mounts = fs::read_to_string("/proc/mounts").unwrap_or_default();
    let mut seen = std::collections::HashSet::new();
    let mut out = Vec::new();
    for line in mounts.lines() {
        let f: Vec<&str> = line.split(' ').collect();
        let [dev, dir, _, opts, ..] = f[..] else { continue };
        // Read-only media such as an ISO is always full by design.
        if opts.split(',').any(|o| o == "ro") {
            continue;
        }
        let root = dir == "/";
        if !(root || dev.starts_with("/dev/") && !dev.starts_with("/dev/loop")) || dir.starts_with("/run/live") || !seen.insert(dev) {
            continue;
        }
        if let Ok((total, free)) = disk_usage(Path::new(dir)) {
            out.push(check("Disk space", free_level(free, total, 15, 5), format!("{dir}: {} {} {}", human_bytes(free), tr("free of", "kosong dari"), human_bytes(total)),
                Some(tr("Remove unused files, or run: sudo apt clean", "Hapus berkas yang tidak dipakai, atau jalankan: sudo apt clean"))));
        }
    }
    out
}

fn memory() -> Check {
    let t = fs::read_to_string("/proc/meminfo").unwrap_or_default();
    let (total, avail) = (meminfo(&t, "MemTotal").unwrap_or(0), meminfo(&t, "MemAvailable").unwrap_or(0));
    check("Memory", free_level(avail, total, 15, 5), format!("{} {} {}", human_bytes(avail), tr("available of", "tersedia dari"), human_bytes(total)),
        Some(tr("Close unused programs, or turn on performance mode: nex settings set performance_mode on", "Tutup program yang tidak dipakai, atau nyalakan mode performa: nex settings set performance_mode on")))
}

fn smart() -> Check {
    // SMART access needs root. Report it instead of silently asking for a password.
    check("Disk health", Level::Skipped, tr("SMART needs administrator rights; run: sudo smartctl -H /dev/sdX", "SMART perlu hak administrator; jalankan: sudo smartctl -H /dev/sdX"), None)
}

fn packages() -> Vec<Check> {
    let t = Duration::from_secs(90);
    let audit = match exec::capture("dpkg", &["--audit"], t) {
        Ok(o) if o.ok() && o.stdout.trim().is_empty() => check("Packages", Level::Ok, tr("no half-installed packages", "tidak ada paket yang setengah terpasang"), None),
        Ok(o) => check("Packages", Level::Failure, o.stdout.lines().next().unwrap_or(tr("dpkg reported a problem", "dpkg melaporkan masalah")), Some("sudo dpkg --configure -a")),
        Err(e) => check("Packages", Level::Skipped, e.to_string(), None),
    };
    let deps = match exec::capture("apt-get", &["-o", "Debug::NoLocking=1", "check"], t) {
        Ok(o) if o.ok() => check("Dependencies", Level::Ok, tr("all dependencies satisfied", "semua dependensi terpenuhi"), None),
        Ok(o) => check("Dependencies", Level::Failure, o.stderr.lines().next().unwrap_or(tr("unmet dependencies", "dependensi belum terpenuhi")), Some("sudo apt --fix-broken install")),
        Err(e) => check("Dependencies", Level::Skipped, e.to_string(), None),
    };
    let updates = match exec::capture("apt-get", &["-s", "-o", "Debug::NoLocking=1", "dist-upgrade"], t) {
        Ok(o) if o.ok() => {
            let all = o.stdout.lines().filter(|l| l.starts_with("Inst ")).count();
            let sec = o.stdout.lines().filter(|l| l.starts_with("Inst ") && l.contains("-security")).count();
            let lvl = if sec > 0 { Level::Warning } else { Level::Ok };
            check("Updates", lvl, if nex_common::i18n::is_indonesian() { format!("{all} tersedia, {sec} keamanan (menurut daftar paket terakhir)") }
                else { format!("{all} available, {sec} security (from the last package list refresh)") }, Some("nex update"))
        }
        Ok(o) => check("Updates", Level::Warning, o.stderr.lines().next().unwrap_or("apt failed"), Some("nex update")),
        Err(e) => check("Updates", Level::Skipped, e.to_string(), None),
    };
    vec![audit, deps, updates]
}

fn has_default_route(table: &str) -> bool {
    table.lines().skip(1).any(|l| {
        let f: Vec<&str> = l.split_whitespace().collect();
        f.get(1) == Some(&"00000000") && f.get(7) == Some(&"00000000")
    })
}

fn network(offline: bool) -> Vec<Check> {
    let route = has_default_route(&fs::read_to_string("/proc/net/route").unwrap_or_default());
    let mut v = vec![check("Network", if route { Level::Ok } else { Level::Warning },
        if route { tr("default route present", "ada rute internet") } else { tr("no default route", "tidak ada rute internet") }, Some(tr("Connect using the network icon, or run: nmtui", "Sambungkan lewat ikon jaringan, atau jalankan: nmtui")))];
    if offline || !route {
        v.push(check("DNS", Level::Skipped, tr("not tested", "tidak diuji"), None));
        return v;
    }
    // The resolver has no timeout argument, so wait on a channel instead.
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || tx.send(("deb.debian.org", 443).to_socket_addrs().is_ok_and(|mut a| a.next().is_some())));
    let ok = rx.recv_timeout(Duration::from_secs(6)).unwrap_or(false);
    v.push(check("DNS", if ok { Level::Ok } else { Level::Warning },
        if ok { tr("deb.debian.org resolves", "deb.debian.org ditemukan") } else { tr("deb.debian.org does not resolve", "deb.debian.org tidak ditemukan") }, Some(tr("Check the DNS settings of the active connection", "Periksa setelan DNS di koneksi yang aktif"))));
    v
}

fn services() -> Vec<Check> {
    let t = Duration::from_secs(20);
    let failed = match exec::capture("systemctl", &["list-units", "--failed", "--plain", "--no-legend"], t) {
        Ok(o) if o.ok() => {
            let units: Vec<&str> = o.stdout.lines().filter_map(|l| l.split_whitespace().next()).collect();
            if units.is_empty() { check("Services", Level::Ok, tr("no failed services", "tidak ada layanan yang gagal"), None) }
            else { check("Services", Level::Failure, format!("{} {}", tr("failed:", "gagal:"), units.join(", ")), Some("systemctl status <service>")) }
        }
        Ok(_) => check("Services", Level::Skipped, tr("systemd is not running", "systemd tidak berjalan"), None),
        Err(e) => check("Services", Level::Skipped, e.to_string(), None),
    };
    if failed.level == Level::Skipped {
        return vec![failed];
    }
    let mut v = vec![failed];
    for (unit, name) in [("NetworkManager.service", "Network service"), ("nex-firewall.service", "Firewall")] {
        let state = exec::capture("systemctl", &["is-active", unit], t).map(|o| o.stdout.trim().to_string()).unwrap_or_default();
        v.push(check(name, if state == "active" { Level::Ok } else { Level::Warning }, format!("{unit}: {state}"),
            Some(if name == "Firewall" { "sudo systemctl enable --now nex-firewall" } else { "sudo systemctl enable --now NetworkManager" })));
    }
    v
}

/// Protections that are on, or that the user can turn on.
fn security() -> Vec<Check> {
    let t = Duration::from_secs(10);
    let run = |p: &str, a: &[&str]| exec::capture(p, a, t).map(|o| o.stdout).unwrap_or_default();
    let encrypted = run("lsblk", &["-rno", "TYPE,MOUNTPOINT"]).lines().any(|l| l == "crypt /");
    let updates = run("systemctl", &["is-enabled", "apt-daily-upgrade.timer"]).trim() == "enabled";
    let secure = fs::read("/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c").ok().map(|v| v.last() == Some(&1));
    let lock = !run("pgrep", &["^(light-locker|mate-screensave|cinnamon-screen|ksmserver|kwin_|gnome-shell)"]).is_empty();
    let apparmor = fs::read_to_string("/sys/module/apparmor/parameters/enabled").is_ok_and(|s| s.trim() == "Y");
    let mut v: Vec<Check> = services().into_iter().filter(|c| c.name == "Firewall").collect();
    v.push(check("Security updates", if updates { Level::Ok } else { Level::Warning },
        if updates { tr("installed automatically every day", "dipasang otomatis setiap hari") } else { tr("not automatic", "tidak otomatis") },
        Some("sudo systemctl enable --now apt-daily-upgrade.timer")));
    v.push(check("Disk encryption", if encrypted { Level::Ok } else { Level::Skipped },
        if encrypted { tr("on", "menyala") } else { tr("off; it can only be chosen during installation", "mati; hanya bisa dipilih saat instalasi") }, None));
    v.push(match secure {
        Some(true) => check("Secure Boot", Level::Ok, tr("on", "menyala"), None),
        Some(false) => check("Secure Boot", Level::Skipped, tr("off; turn it on in the UEFI settings", "mati; nyalakan di setelan UEFI"), None),
        None if fs::metadata("/sys/firmware/efi").is_ok() => check("Secure Boot", Level::Skipped, tr("not offered by this computer's UEFI", "tidak disediakan UEFI komputer ini"), None),
        None => check("Secure Boot", Level::Skipped, tr("not available with legacy BIOS", "tidak tersedia di BIOS lama"), None),
    });
    v.push(check("Program limits", if apparmor { Level::Ok } else { Level::Warning },
        if apparmor { tr("AppArmor is on", "AppArmor menyala") } else { tr("AppArmor is off", "AppArmor mati") }, None));
    // The live session has no password, so it must not lock.
    let live = fs::metadata("/run/live/medium").is_ok();
    v.push(if live && !lock { check("Screen lock", Level::Skipped, tr("off while trying NEX OS; on after installation", "mati selama mencoba NEX OS; menyala setelah dipasang"), None) }
        else { check("Screen lock", if lock { Level::Ok } else { Level::Warning },
        if lock { tr("on", "menyala") } else { tr("not running in this session", "tidak berjalan di sesi ini") }, Some("light-locker &")) });
    v
}

/// Names stay English in the JSON output, which scripts read.
fn shown(name: &str) -> &str {
    let id = match name {
        "Disk space" => "Ruang disk",
        "Disk health" => "Kesehatan disk",
        "Memory" => "Memori",
        "Packages" => "Paket",
        "Dependencies" => "Dependensi",
        "Updates" => "Update",
        "Network" => "Jaringan",
        "Services" => "Layanan",
        "Security updates" => "Update keamanan",
        "Disk encryption" => "Enkripsi disk",
        "Program limits" => "Batas program",
        "Screen lock" => "Kunci layar",
        "Network service" => "Layanan jaringan",
        other => other,
    };
    tr(name, id)
}

fn everything(offline: bool) -> Vec<Check> {
    let mut all = disks();
    all.push(smart());
    all.push(memory());
    let (net, pkg, svc) = std::thread::scope(|s| {
        let (n, p, v) = (s.spawn(|| network(offline)), s.spawn(packages), s.spawn(services));
        (n.join().unwrap_or_default(), p.join().unwrap_or_default(), v.join().unwrap_or_default())
    });
    all.extend(net.into_iter().chain(pkg).chain(svc));
    all
}

fn main() -> anyhow::Result<ExitCode> {
    let cli = Cli::parse();
    let all = if cli.security { security() } else { everything(cli.offline) };
    let worst = all.iter().map(|c| c.level).max().unwrap_or(Level::Ok);
    if cli.json {
        println!("{}", serde_json::to_string_pretty(&all)?);
    } else {
        for c in &all {
            let (mark, color) = match c.level {
                Level::Ok => ("  ok  ", style::EMERALD), Level::Skipped => (" skip ", style::DIM),
                Level::Warning => (" warn ", style::YELLOW), Level::Failure => (" FAIL ", style::RED),
            };
            println!("[{}] {:<17} {}", style::paint(color, mark), shown(c.name), nex_common::validate::printable(&c.detail));
            if let Some(f) = c.fix {
                println!("{:27}{}: {f}", "", tr("Fix", "Solusi"));
            }
        }
    }
    Ok(ExitCode::from(match worst { Level::Ok | Level::Skipped => 0, Level::Warning => 1, Level::Failure => 2 }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn thresholds() {
        assert_eq!(free_level(50, 100, 15, 5), Level::Ok);
        assert_eq!(free_level(10, 100, 15, 5), Level::Warning);
        assert_eq!(free_level(1, 100, 15, 5), Level::Failure);
        assert_eq!(free_level(0, 0, 15, 5), Level::Skipped);
        assert_eq!(free_level(u64::MAX, u64::MAX, 15, 5), Level::Ok);
    }
    #[test]
    fn default_route() {
        let h = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n";
        assert!(has_default_route(&format!("{h}eth0 00000000 0202000A 0003 0 0 100 00000000 0 0 0\n")));
        assert!(!has_default_route(&format!("{h}eth0 0002000A 00000000 0001 0 0 100 00FFFFFF 0 0 0\n")));
        assert!(!has_default_route(""));
    }
    #[test]
    fn fixes_only_accompany_problems() {
        assert!(check("x", Level::Ok, "", Some("do")).fix.is_none());
        assert!(check("x", Level::Failure, "", Some("do")).fix.is_some());
    }
}
