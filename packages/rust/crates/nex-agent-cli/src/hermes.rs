//! Talks to an installed Hermes Agent through its documented command line.
//!
//! NEX always passes `--toolsets clarify`. In Hermes 0.19 that exposes only the
//! question-asking tool. An *empty* toolset list would enable every tool, including
//! the terminal, so the value must never be blank (see docs/hermes-agent.md).
use anyhow::{bail, Context, Result};
use nex_common::{exec, paths};
use std::{io::{Read, Write}, os::unix::fs::OpenOptionsExt, path::PathBuf, process::{Command, Stdio}};

pub const CHAT_TOOLSET: &str = "clarify";

/// The copy that comes with NEX OS (package nex-hermes).
const BUNDLED: &str = "/usr/lib/nex/hermes/bin/hermes";

/// A copy the user installed comes first: it may be newer.
pub fn find() -> Result<PathBuf> {
    for p in [paths::data_dir().join("hermes/bin/hermes"), BUNDLED.into()] {
        if p.is_file() {
            return Ok(p);
        }
    }
    exec::which("hermes")
        .or_else(|| Some(paths::home().join(".local/bin/hermes")).filter(|p| p.is_file()))
        .context("Hermes Agent is not installed. Run: nex agent install")
}

fn hermes_home() -> PathBuf {
    std::env::var_os("HERMES_HOME").map(PathBuf::from).filter(|p| p.is_absolute()).unwrap_or_else(|| paths::home().join(".hermes"))
}

fn config_path() -> PathBuf {
    hermes_home().join("config.yaml")
}

/// The variable in Hermes' .env file that holds the key for the user's own provider.
pub const KEY_NAME: &str = "NEX_AI_API_KEY";

/// One line with the key; an empty line means that the provider needs none.
pub fn read_key(input: impl Read) -> Result<Option<String>> {
    let mut text = String::new();
    input.take(4097).read_to_string(&mut text).context("the API key is not text")?;
    let key = text.trim();
    if key.len() > 4096 || !key.chars().all(|c| c.is_ascii_graphic() && !"\"'\\`$#{}".contains(c)) {
        bail!("this does not look like an API key: it has spaces or special characters");
    }
    Ok(Some(key.to_string()).filter(|k| !k.is_empty()))
}

/// Replace or remove the key. The file stays readable only by its owner.
pub fn save_key(key: Option<&str>) -> Result<()> {
    let dir = hermes_home();
    paths::ensure_private_dir(&dir)?;
    // Follow a link, so that a .env kept elsewhere stays a link.
    let path = dir.join(".env").canonicalize().unwrap_or_else(|_| dir.join(".env"));
    let old = match std::fs::read_to_string(&path) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(e).context("cannot read Hermes' .env file"),
    };
    let new = with_key(&old, key);
    if new == old {
        return Ok(());
    }
    let tmp = path.with_file_name(format!(".env.nex-{}", std::process::id()));
    let _ = std::fs::remove_file(&tmp);
    let mut f = std::fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&tmp)?;
    f.write_all(new.as_bytes()).and_then(|()| f.sync_all()).and_then(|()| std::fs::rename(&tmp, &path)).context("cannot save the API key")
}

fn with_key(old: &str, key: Option<&str>) -> String {
    let mut out: String = old.lines().filter(|l| l.split('=').next().map(str::trim) != Some(KEY_NAME)).flat_map(|l| [l, "\n"]).collect();
    if let Some(k) = key {
        out += &format!("{KEY_NAME}={k}\n");
    }
    out
}

/// Checks a base URL. A key travels unencrypted over http, so that is only for
/// this computer and the local network.
pub fn endpoint(url: &str) -> Result<String> {
    let url = url.trim().trim_end_matches('/');
    let (scheme, rest) = url.split_once("://").context("the base URL must start with https:// or http://")?;
    let host = host(url);
    if host.is_empty() || rest.contains(['?', '#', '@']) || !url.chars().all(|c| c.is_ascii_graphic() && !"\"'\\`${}<>".contains(c)) {
        bail!("this is not a valid base URL: {url:?}");
    }
    let near = is_local(url) || host.ends_with(".local") || match host.parse() {
        Ok(std::net::IpAddr::V4(ip)) => ip.is_private(),
        Ok(std::net::IpAddr::V6(ip)) => ip.is_unique_local(),
        Err(_) => false,
    };
    match scheme.to_ascii_lowercase().as_str() {
        "https" => {}
        "http" if near => {}
        "http" => bail!("use https:// for a provider on the internet, or others can read your API key"),
        _ => bail!("the base URL must start with https:// or http://"),
    }
    Ok(url.to_string())
}

/// `base_url` from the `model:` section of Hermes' config.yaml.
pub fn base_url(yaml: &str) -> Option<String> {
    let mut in_model = false;
    for l in yaml.lines() {
        if !l.starts_with([' ', '\t', '#']) && !l.trim().is_empty() {
            in_model = l.trim_end() == "model:";
        } else if let Some(v) = l.trim().strip_prefix("base_url:").filter(|_| in_model) {
            return Some(v.trim().trim_matches(['"', '\'']).to_string()).filter(|v| !v.is_empty());
        }
    }
    None
}

fn host(url: &str) -> &str {
    let Some((_, rest)) = url.split_once("://") else { return "" };
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let host = authority.rsplit('@').next().unwrap_or("");
    if host.starts_with('[') { host.split(']').next().unwrap_or("").trim_start_matches('[') } else { host.split(':').next().unwrap_or("") }
}

/// True only when the URL's host is this computer.
pub fn is_local(url: &str) -> bool {
    let host = host(url);
    host == "localhost" || host.parse::<std::net::IpAddr>().is_ok_and(|ip| ip.is_loopback())
}

pub fn local_model() -> bool {
    std::fs::read_to_string(config_path()).ok().and_then(|t| base_url(&t)).is_some_and(|u| is_local(&u))
}

/// A Hermes command that runs in a neutral directory, without inherited approval bypasses.
pub fn command() -> Result<Command> {
    let dir = paths::data_dir();
    paths::ensure_private_dir(&dir)?;
    let mut c = Command::new(find()?);
    // Hermes would download a scanner program by itself. Only the user decides what is downloaded.
    if std::env::var_os("TIRITH_ENABLED").is_none() {
        c.env("TIRITH_ENABLED", "false");
    }
    c.current_dir(dir).env_remove("HERMES_YOLO_MODE").env_remove("HERMES_ACCEPT_HOOKS").env("PYTHONWARNINGS", "ignore");
    Ok(c)
}

#[derive(Debug, PartialEq)]
pub struct Reply {
    pub answer: String,
    pub session: Option<String>,
}

fn session_ok(s: &str) -> bool {
    !s.is_empty() && s.len() <= 64 && !s.starts_with('-') && s.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
}

/// Separate the answer from the `session_id:` trailer of `hermes chat --quiet`.
pub fn parse_reply(stdout: &str, stderr: &str) -> Reply {
    let find = |t: &str| t.lines().rev().find_map(|l| l.trim().strip_prefix("session_id:").map(|s| s.trim().to_string()));
    let answer = stdout
        .lines()
        .filter(|l| !l.trim_start().starts_with("session_id:") && !l.contains("tirith security scanner"))
        .collect::<Vec<_>>()
        .join("\n");
    Reply { answer: answer.trim().into(), session: find(stdout).or_else(|| find(stderr)).filter(|s| session_ok(s)) }
}

/// One question, one answer, no tools that can touch the computer.
pub fn ask(prompt: &str, session: Option<&str>) -> Result<Reply> {
    let mut c = command()?;
    c.args(["chat", "--quiet", "--cli", "--ignore-rules", "--source", "nex", "--toolsets", CHAT_TOOLSET, "--max-turns", "4"]);
    if let Some(s) = session {
        if !session_ok(s) {
            bail!("invalid session id");
        }
        c.args(["--resume", s]);
    }
    let out = c.arg(format!("--query={prompt}")).stdin(Stdio::null()).output().context("cannot start Hermes Agent")?;
    let r = parse_reply(&String::from_utf8_lossy(&out.stdout), &String::from_utf8_lossy(&out.stderr));
    if !out.status.success() || r.answer.is_empty() {
        let e = String::from_utf8_lossy(&out.stderr);
        bail!("Hermes Agent gave no answer ({}). {}\nCheck the provider with: nex agent setup", out.status, nex_common::validate::printable(e.trim()));
    }
    Ok(r)
}

/// Shell commands suggested in fenced code blocks.
pub fn commands(answer: &str) -> Vec<String> {
    let mut found = Vec::new();
    let mut block: Option<(bool, Vec<&str>)> = None;
    for line in answer.lines() {
        let t = line.trim_start();
        if let Some(info) = t.strip_prefix("```") {
            match block.take() {
                Some((true, lines)) if lines.iter().any(|l| !l.trim().is_empty()) => found.push(lines.join("\n")),
                Some(_) => {}
                None => block = Some((matches!(info.trim(), "bash" | "sh" | "shell" | "zsh"), Vec::new())),
            }
        } else if let Some((_, lines)) = block.as_mut() {
            lines.push(line);
        }
    }
    found
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn toolset_is_never_blank() {
        assert!(!CHAT_TOOLSET.trim().is_empty());
    }
    #[test]
    fn splits_reply() {
        let r = parse_reply("  ⚠ tirith security scanner enabled but not available\nHello\n```bash\nls\n```\n\nsession_id: 2026_ab1\n", "");
        assert_eq!(r, Reply { answer: "Hello\n```bash\nls\n```".into(), session: Some("2026_ab1".into()) });
        assert_eq!(parse_reply("x", "session_id: --yolo").session, None);
    }
    #[test]
    fn extracts_only_closed_shell_blocks() {
        let t = "a\n```bash\nls\ncd /\n```\n```python\nprint(1)\n```\n```sh\n\n```\n```bash\nrm -rf unfinished";
        assert_eq!(commands(t), ["ls\ncd /"]);
    }
    #[test]
    fn local_urls() {
        for u in ["http://localhost:11434/v1", "http://127.0.0.1/v1", "http://[::1]:8080"] { assert!(is_local(u), "{u}"); }
        for u in ["https://openrouter.ai/api", "http://localhost.evil.com", "http://127.0.0.1@evil.com/", "http://evil.com/?x=://localhost", "localhost"] { assert!(!is_local(u), "{u}"); }
    }
    #[test]
    fn reads_only_the_model_section() {
        assert_eq!(base_url("model:\n  provider: custom\n  base_url: \"http://localhost:1/v1\"\n").as_deref(), Some("http://localhost:1/v1"));
        assert_eq!(base_url("other:\n  base_url: http://localhost\nmodel:\n  default: x\n"), None);
    }
    #[test]
    fn base_urls() {
        assert_eq!(endpoint(" https://api.example.com/v1/ ").unwrap(), "https://api.example.com/v1");
        for ok in ["http://127.0.0.1:11434/v1", "http://localhost:1234", "http://192.168.1.5:8000/v1", "http://[::1]:80/v1", "http://pc.local/v1"] {
            assert!(endpoint(ok).is_ok(), "{ok}");
        }
        for bad in ["http://api.example.com/v1", "http://127.0.0.1.example.com", "http://8.8.8.8/v1", "api.example.com", "ftp://x.y", "https://", "https://u:p@x.y", "https://x.y/v1?k=1", "https://x.y/${HOME}", "https://x y"] {
            assert!(endpoint(bad).is_err(), "{bad}");
        }
    }
    #[test]
    fn keys() {
        assert_eq!(read_key(&b"sk-abc_1.2:3=\n"[..]).unwrap().as_deref(), Some("sk-abc_1.2:3="));
        assert_eq!(read_key(&b"\n"[..]).unwrap(), None);
        assert!(read_key(&b"a b"[..]).is_err() && read_key(&b"a\nB=1"[..]).is_err() && read_key(&b"${HOME}"[..]).is_err());
        assert_eq!(with_key("A=1\nNEX_AI_API_KEY=old\nB=2", Some("new")), "A=1\nB=2\nNEX_AI_API_KEY=new\n");
        assert_eq!(with_key("NEX_AI_API_KEY=old\n", None), "");
    }
}
