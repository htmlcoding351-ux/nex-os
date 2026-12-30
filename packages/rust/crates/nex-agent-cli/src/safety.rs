//! Rules that decide what may leave this computer and what needs extra care.
use crate::{document, hermes::Failure};
use anyhow::{bail, Context, Result};
use nex_common::i18n::tr;
use std::{fs, io::Read, path::{Path, PathBuf}};

/// Why a file looks private, if it does. `path` must already be canonical.
pub fn sensitive_path(path: &Path) -> Option<&'static str> {
    let has = |n: &str| path.components().any(|c| c.as_os_str() == n);
    let name = path.file_name().unwrap_or_default().to_string_lossy().to_lowercase();
    if has(".ssh") || has(".gnupg") || name.starts_with("id_") && !name.ends_with(".pub") {
        return Some(tr("it is in a key directory or is a private key", "berada di folder kunci (key directory) atau kunci pribadi"));
    }
    if has(".password-store") || has("keyrings") || has(".aws") || has(".kube") || has(".mozilla") || has("chromium") || has(".hermes") {
        return Some(tr("it is in a credential or browser profile directory", "berada di folder kata sandi atau profil browser"));
    }
    let secret_names = [".env", ".netrc", ".pgpass", ".git-credentials", ".npmrc", ".pypirc", "shadow", "gshadow", "credentials", "credentials.json"];
    if secret_names.contains(&name.as_str()) || name.starts_with(".env.") {
        return Some(tr("it usually stores passwords or tokens", "biasanya berisi kata sandi atau token"));
    }
    if [".pem", ".key", ".p12", ".pfx", ".kdbx", ".keystore", ".jks"].iter().any(|e| name.ends_with(e)) {
        return Some(tr("it is a key or password container", "berisi kunci atau kata sandi"));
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

pub const KEY_INSIDE: (&str, &str) = ("it contains something that looks like a key or token", "isinya mirip API key atau token");

/// Refusals that the user may overrule after reading them.
pub fn private(what: &str, why: &str) -> anyhow::Error {
    let text = tr("Not sent: {} looks private. Send it only if you are sure.", "Tidak dikirim: {} tampaknya rahasia. Kirim hanya kalau kamu yakin.");
    Failure::new("private", &text.replace("{}", what), why).into()
}

/// Read a file the user explicitly named. Private-looking files need `allow_sensitive`.
/// Long documents are cut, and the text says so.
pub fn read_selected(path: &Path, max: u64, allow_sensitive: bool) -> Result<(PathBuf, String)> {
    // Resolve links first, so that notes.txt -> ~/.ssh/id_ed25519 is caught.
    let real = fs::canonicalize(path).with_context(|| format!("cannot open {}", path.display()))?;
    let meta = fs::metadata(&real)?;
    if !meta.is_file() {
        bail!("{} is not a regular file", path.display());
    }
    if let (Some(why), false) = (sensitive_path(&real), allow_sensitive) {
        return Err(private(&real.display().to_string(), why));
    }
    if let Some(kind) = document::kind(&real) {
        let mut text = document::text(&real, &kind)?;
        if contains_secret(&text) && !allow_sensitive {
            return Err(private(&path.display().to_string(), tr(KEY_INSIDE.0, KEY_INSIDE.1)));
        }
        if text.len() as u64 > max {
            let end = (0..=max as usize).rev().find(|i| text.is_char_boundary(*i)).unwrap_or(0);
            text.truncate(end);
            text += "\n[NEX OS: the document is longer; only this first part was sent. Tell the user so.]\n";
        }
        return Ok((real, text));
    }
    if meta.len() > max {
        bail!("{} is larger than {} KiB (assistant.max_file_kib)", path.display(), max / 1024);
    }
    let mut text = String::new();
    fs::File::open(&real)?.take(max + 1).read_to_string(&mut text).with_context(|| format!("{} is not UTF-8 text", path.display()))?;
    if text.contains('\0') {
        bail!("{} is not a text file", path.display());
    }
    if contains_secret(&text) && !allow_sensitive {
        return Err(private(&path.display().to_string(), tr(KEY_INSIDE.0, KEY_INSIDE.1)));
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

/// The sentence for one risk in the language of the user.
pub fn risk_text(risk: &str) -> String {
    let id = match risk {
        "uses administrator rights" => "memakai hak administrator",
        "can permanently delete data" => "bisa menghapus data selamanya",
        "uses the network" => "memakai jaringan",
        "runs code that is not fully shown here" => "menjalankan kode yang tidak terlihat semua di sini",
        other => other,
    };
    format!("{} {}", tr("this", "ini"), tr(risk, id))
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
