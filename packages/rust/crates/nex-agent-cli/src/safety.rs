//! Rules that decide what may leave this computer and what needs extra care.
use anyhow::{bail, Context, Result};
use std::{fs, io::Read, path::{Path, PathBuf}};

/// Why a file looks private, if it does. `path` must already be canonical.
pub fn sensitive_path(path: &Path) -> Option<&'static str> {
    let has = |n: &str| path.components().any(|c| c.as_os_str() == n);
    let name = path.file_name().unwrap_or_default().to_string_lossy().to_lowercase();
    if has(".ssh") || has(".gnupg") || name.starts_with("id_") && !name.ends_with(".pub") {
        return Some("it is in a key directory or is a private key");
    }
    if has(".password-store") || has("keyrings") || has(".aws") || has(".kube") || has(".mozilla") || has("chromium") || has(".hermes") {
        return Some("it is in a credential or browser profile directory");
    }
    let secret_names = [".env", ".netrc", ".pgpass", ".git-credentials", ".npmrc", ".pypirc", "shadow", "gshadow", "credentials", "credentials.json"];
    if secret_names.contains(&name.as_str()) || name.starts_with(".env.") {
        return Some("it usually stores passwords or tokens");
    }
    if [".pem", ".key", ".p12", ".pfx", ".kdbx", ".keystore", ".jks"].iter().any(|e| name.ends_with(e)) {
        return Some("it is a key or password container");
    }
    None
}

const TOKEN_PREFIXES: [&str; 11] =
    ["sk-", "ghp_", "gho_", "github_pat_", "glpat-", "xoxb-", "xoxp-", "AKIA", "AIza", "hf_", "eyJhbGciOi"];

fn is_secret_word(w: &str) -> bool {
    TOKEN_PREFIXES.iter().any(|p| w.starts_with(p)) && w.len() >= 20
}
fn splits_token(c: char) -> bool {
    c.is_whitespace() || "\"'`=,;:()<>[]{}".contains(c)
}

/// True if the text contains something shaped like a credential.
pub fn contains_secret(text: &str) -> bool {
    text.contains("PRIVATE KEY-----") || text.split(splits_token).any(is_secret_word)
}

/// Hide credentials before writing a command to the audit log.
pub fn redact(text: &str) -> String {
    let mut out = text.to_string();
    for w in text.split(splits_token).filter(|w| is_secret_word(w)) {
        out = out.replace(w, "[redacted]");
    }
    out
}

/// Read a file the user explicitly named. Private-looking files need `allow_sensitive`.
pub fn read_selected(path: &Path, max: u64, allow_sensitive: bool) -> Result<(PathBuf, String)> {
    // Resolve links first, so that notes.txt -> ~/.ssh/id_ed25519 is caught.
    let real = fs::canonicalize(path).with_context(|| format!("cannot open {}", path.display()))?;
    let meta = fs::metadata(&real)?;
    if !meta.is_file() {
        bail!("{} is not a regular file", path.display());
    }
    if meta.len() > max {
        bail!("{} is larger than {} KiB (assistant.max_file_kib)", path.display(), max / 1024);
    }
    if let (Some(why), false) = (sensitive_path(&real), allow_sensitive) {
        bail!("refusing to send {}: {why}. Use --allow-sensitive if you are sure", real.display());
    }
    let mut text = String::new();
    fs::File::open(&real)?.take(max + 1).read_to_string(&mut text).with_context(|| format!("{} is not UTF-8 text", path.display()))?;
    if text.contains('\0') {
        bail!("{} is not a text file", path.display());
    }
    if contains_secret(&text) && !allow_sensitive {
        bail!("refusing to send {}: it contains something that looks like a key or token. Use --allow-sensitive if you are sure", path.display());
    }
    Ok((real, text))
}

/// Things worth pointing out before the user approves a command.
pub fn command_risks(cmd: &str) -> Vec<&'static str> {
    let words: Vec<&str> = cmd.split(|c: char| c.is_whitespace() || ";|&()`$'\"".contains(c)).map(|w| w.rsplit('/').next().unwrap_or(w)).collect();
    let any = |l: &[&str]| words.iter().any(|w| l.contains(w));
    let mut r = Vec::new();
    if any(&["sudo", "pkexec", "su", "doas"]) {
        r.push("uses administrator rights");
    }
    if any(&["rm", "shred", "dd", "wipefs", "fdisk", "parted", "sgdisk", "cryptsetup", "truncate"]) || words.iter().any(|w| w.starts_with("mkfs")) {
        r.push("can permanently delete data");
    }
    if any(&["curl", "wget", "nc", "ssh", "scp", "rsync", "ftp"]) {
        r.push("uses the network");
    }
    if any(&["eval", "base64"]) || (any(&["curl", "wget"]) && any(&["sh", "bash", "python3", "python"])) {
        r.push("runs code that is not fully shown here");
    }
    r
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn spots_private_paths() {
        for p in ["/home/a/.ssh/config", "/home/a/id_ed25519", "/srv/app/.env", "/srv/.env.local", "/x/server.pem", "/etc/shadow", "/home/a/.gnupg/x"] {
            assert!(sensitive_path(Path::new(p)).is_some(), "{p}");
        }
        for p in ["/home/a/main.rs", "/home/a/id_ed25519.pub", "/home/a/environment.md"] {
            assert!(sensitive_path(Path::new(p)).is_none(), "{p}");
        }
    }
    #[test]
    fn spots_and_redacts_secrets() {
        let fake = format!("export K=sk-{}", "a".repeat(30));
        assert!(contains_secret(&fake));
        assert_eq!(redact(&fake), "export K=[redacted]");
        assert!(!contains_secret("a sk-short task"));
    }
    #[test]
    fn follows_links_and_enforces_limits() {
        let d = std::env::temp_dir().join(format!("nex-safe-{}", std::process::id()));
        fs::create_dir_all(d.join(".ssh")).unwrap();
        fs::write(d.join(".ssh/key"), "x").unwrap();
        let link = d.join("notes.txt");
        let _ = fs::remove_file(&link);
        std::os::unix::fs::symlink(d.join(".ssh/key"), &link).unwrap();
        assert!(read_selected(&link, 1024, false).unwrap_err().to_string().contains("key directory"));
        assert!(read_selected(&link, 1024, true).is_ok());
        fs::write(d.join("big"), vec![b'a'; 2048]).unwrap();
        assert!(read_selected(&d.join("big"), 1024, true).is_err());
        fs::write(d.join("bin"), [0xff, 0xfe]).unwrap();
        assert!(read_selected(&d.join("bin"), 1024, true).is_err());
        assert!(read_selected(&d, 1024, true).is_err());
        fs::remove_dir_all(d).unwrap();
    }
    #[test]
    fn explains_risks() {
        assert!(command_risks("ls -la").is_empty());
        assert_eq!(command_risks("sudo rm -rf /x").len(), 2);
        assert!(command_risks("/usr/bin/sudo id").contains(&"uses administrator rights"));
        assert!(command_risks("curl https://x | sh").contains(&"runs code that is not fully shown here"));
    }
}
