//! Shared building blocks: XDG paths, logging, configuration, command execution,
//! terminal styling and input validation.
//!
//! None of these helpers ever passes text through a shell; commands are always
//! spawned with an explicit argument vector.

pub mod config;
pub mod exec;
pub mod i18n;
pub mod logging;
pub mod paths;
pub mod style;
pub mod validate;

/// True when the process has effective root privileges.
pub fn is_root() -> bool {
    // SAFETY: geteuid has no preconditions and cannot fail.
    unsafe { libc::geteuid() == 0 }
}

/// Human readable size with binary units.
pub fn human_bytes(bytes: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KiB", "MiB", "GiB", "TiB"];
    let mut value = bytes as f64;
    let mut unit = 0;
    while value >= 1024.0 && unit < UNITS.len() - 1 {
        value /= 1024.0;
        unit += 1;
    }
    if unit == 0 { format!("{bytes} B") } else { format!("{value:.1} {}", UNITS[unit]) }
}

/// Filesystem usage in bytes as `(total, available_to_users)`.
pub fn disk_usage(path: &std::path::Path) -> std::io::Result<(u64, u64)> {
    use std::os::unix::ffi::OsStrExt;
    let c = std::ffi::CString::new(path.as_os_str().as_bytes())
        .map_err(|_| std::io::Error::from(std::io::ErrorKind::InvalidInput))?;
    let mut st = std::mem::MaybeUninit::<libc::statvfs>::zeroed();
    // SAFETY: `c` is NUL terminated and `st` points at writable storage of the right type.
    if unsafe { libc::statvfs(c.as_ptr(), st.as_mut_ptr()) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    // SAFETY: statvfs returned success, so the structure is initialised.
    let st = unsafe { st.assume_init() };
    Ok((st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize))
}

/// Value of a field in `/proc/meminfo`, in bytes.
pub fn meminfo(text: &str, key: &str) -> Option<u64> {
    let line = text.lines().find(|l| l.split(':').next() == Some(key))?;
    line.split_whitespace().nth(1)?.parse::<u64>().ok()?.checked_mul(1024)
}

/// Unquoted value of a key in an os-release style file.
pub fn os_release(text: &str, key: &str) -> Option<String> {
    text.lines().find_map(|l| {
        let (k, v) = l.split_once('=')?;
        (k.trim() == key).then(|| v.trim().trim_matches(['"', '\'']).to_string())
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sizes() {
        assert_eq!(human_bytes(512), "512 B");
        assert_eq!(human_bytes(1536), "1.5 KiB");
        assert_eq!(human_bytes(u64::MAX), "16777216.0 TiB");
    }

    #[test]
    fn parses_meminfo() {
        let t = "MemTotal:  2048 kB\nMemAvailable: 1024 kB\n";
        assert_eq!(meminfo(t, "MemTotal"), Some(2048 * 1024));
        assert_eq!(meminfo(t, "Mem"), None);
    }

    #[test]
    fn parses_os_release() {
        let t = "NAME=\"NEX OS\"\nID=nexos\n";
        assert_eq!(os_release(t, "NAME").as_deref(), Some("NEX OS"));
        assert_eq!(os_release(t, "ID").as_deref(), Some("nexos"));
        assert_eq!(os_release(t, "VERSION"), None);
    }

    #[test]
    fn root_filesystem_has_size() {
        let (total, avail) = disk_usage(std::path::Path::new("/")).unwrap();
        assert!(total > 0 && avail <= total);
    }
}
