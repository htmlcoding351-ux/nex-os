//! Talks to an installed Hermes Agent through its documented command line.
//!
//! NEX always passes `--toolsets clarify`. In Hermes 0.19 that exposes only the
//! question-asking tool. An *empty* toolset list would enable every tool, including
//! the terminal, so the value must never be blank (see docs/hermes-agent.md).
//! Questions go through `agent/bridge.py`, which takes that last tool away as well,
//! passes the answer on while it is written and reports why a request failed.
use anyhow::{bail, Context, Result};
use nex_common::{exec, i18n::tr, paths, validate::printable};
use serde_json::{json, Value};
use std::{fmt, io::{BufRead, BufReader, Read, Write}, os::unix::fs::OpenOptionsExt, path::PathBuf, process::{Command, Stdio}};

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

/// A value from the `model:` section of Hermes' config.yaml.
fn model_value(yaml: &str, key: &str) -> Option<String> {
    let clean = |v: &str| Some(v.trim().trim_matches(['"', '\'']).to_string()).filter(|v| !v.is_empty());
    let mut in_model = false;
    for l in yaml.lines() {
        if !l.starts_with([' ', '\t', '#']) && !l.trim().is_empty() {
            // Hermes also accepts the short form "model: NAME".
            match l.strip_prefix("model:") {
                Some(v) if key == "default" && !v.trim().is_empty() => return clean(v),
                m => in_model = m.is_some_and(|v| v.trim().is_empty()),
            }
        } else if let Some(v) = l.trim().strip_prefix(key).and_then(|v| v.strip_prefix(':')).filter(|_| in_model) {
            return clean(v);
        }
    }
    None
}

/// `base_url` from the `model:` section of Hermes' config.yaml.
pub fn base_url(yaml: &str) -> Option<String> {
    model_value(yaml, "base_url")
}

/// Which model answers, and where it runs.
#[derive(Default)]
pub struct Model {
    pub name: String,
    pub provider: String,
    pub local: bool,
}

pub fn model() -> Model {
    let yaml = std::fs::read_to_string(config_path()).unwrap_or_default();
    let url = base_url(&yaml).unwrap_or_default();
    let provider = model_value(&yaml, "provider").filter(|p| p != "custom" && p != "auto");
    Model { name: model_value(&yaml, "default").unwrap_or_default(), provider: provider.unwrap_or_else(|| host(&url).to_string()), local: is_local(&url) }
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
    command_for(find()?)
}

fn command_for(program: PathBuf) -> Result<Command> {
    let dir = paths::data_dir();
    paths::ensure_private_dir(&dir)?;
    let mut c = Command::new(program);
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

/// Why there is no answer, in words that say what to do about it.
#[derive(Debug)]
pub struct Failure {
    /// key, balance, model, busy, server, network, setup, private or other
    pub kind: &'static str,
    pub text: String,
    pub detail: String,
}

impl Failure {
    pub fn new(kind: &'static str, text: &str, detail: &str) -> Self {
        Self { kind, text: text.into(), detail: printable(detail.trim()) }
    }

    /// Hermes writes "HTTP 401: ..." when the provider answered, and "Connection error." when nobody did.
    fn from_hermes(error: &str) -> Self {
        let code: u16 = error.split("HTTP ").nth(1).and_then(|t| t.get(..3)).and_then(|c| c.parse().ok()).unwrap_or(0);
        let low = error.to_lowercase();
        let has = |words: &[&str]| words.iter().any(|w| low.contains(w));
        if low.contains("isn't configured yet") {
            return Self::new("setup", tr("No AI model has been chosen yet.", "Model AI belum dipilih."), "");
        }
        let (kind, text) = if code == 402 || has(&["insufficient balance", "insufficient_quota", "exceeded your current quota", "credit balance"]) {
            ("balance", tr("The balance or quota of your AI account is used up. Top it up at the provider, or choose another model.", "Saldo atau kuota akun AI-mu habis. Isi ulang di provider, atau pilih model lain."))
        } else if matches!(code, 401 | 403) || has(&["invalid api key", "incorrect api key", "no api key"]) {
            ("key", tr("The provider refused the API key. Check it, or enter a new one.", "Provider menolak API key-nya. Periksa lagi, atau masukkan yang baru."))
        } else if code == 404 || has(&["model not found", "model_not_found"]) {
            ("model", tr("The provider does not have this model, or the base URL is wrong. Choose the model again.", "Model ini tidak ada di provider, atau base URL-nya salah. Pilih modelnya lagi."))
        } else if code == 429 {
            ("busy", tr("Too many questions in a short time. Wait a minute and try again.", "Terlalu banyak pertanyaan dalam waktu singkat. Tunggu satu menit lalu coba lagi."))
        } else if code >= 500 {
            ("server", tr("The provider has a problem right now. Try again in a moment.", "Provider sedang bermasalah. Coba lagi sebentar lagi."))
        } else if has(&["connection", "timed out", "timeout", "name resolution", "unreachable"]) {
            ("network", if model().local { tr("The AI server on this computer does not answer. Start it (for example Ollama or LM Studio) and try again.", "Server AI di komputer ini tidak menjawab. Nyalakan dulu (misalnya Ollama atau LM Studio), lalu coba lagi.") }
                else { tr("The provider cannot be reached. Check your internet connection and try again.", "Provider tidak bisa dihubungi. Periksa internetmu lalu coba lagi.") })
        } else if model().name.is_empty() {
            ("setup", tr("No AI model has been chosen yet.", "Model AI belum dipilih."))
        } else {
            ("other", tr("The assistant did not answer.", "Asisten tidak menjawab."))
        };
        Self::new(kind, text, error)
    }
}

impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.text)?;
        if self.detail.is_empty() { Ok(()) } else { write!(f, "\n({})", self.detail) }
    }
}
impl std::error::Error for Failure {}

/// Starts every line that bridge.py writes for us.
const MARK: &str = "\u{1e}nex:";

fn bridge() -> Option<(PathBuf, PathBuf)> {
    // Beside the real file, because a link may stand in ~/.local/bin.
    let python = find().ok()?.canonicalize().ok()?.with_file_name("python3");
    let script = std::env::var_os("NEX_ASSISTANT_BRIDGE").map_or_else(|| "/usr/lib/nex/assistant/bridge.py".into(), PathBuf::from);
    (python.is_file() && script.is_file()).then_some((python, script))
}

/// Send one request to bridge.py and hand over its replies. Returns what it wrote to stderr.
fn talk(request: &Value, mut each: impl FnMut(Value)) -> Result<String> {
    let Some((python, script)) = bridge() else { bail!("no bridge to Hermes Agent") };
    let mut child = command_for(python)?.arg(script).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().context("cannot start Hermes Agent")?;
    let mut err = child.stderr.take().context("no stderr")?;
    let errors = std::thread::spawn(move || {
        let mut v = Vec::new();
        let _ = err.read_to_end(&mut v);
        String::from_utf8_lossy(&v).into_owned()
    });
    // A failure to write shows up as a missing reply.
    let _ = child.stdin.take().context("no stdin")?.write_all(request.to_string().as_bytes());
    for line in BufReader::new(child.stdout.take().context("no stdout")?).split(b'\n') {
        let line = line?;
        if let Some(v) = String::from_utf8_lossy(&line).split_once(MARK).and_then(|(_, d)| serde_json::from_str(d).ok()) {
            each(v);
        }
    }
    child.wait()?;
    Ok(errors.join().unwrap_or_default())
}

/// One question, one answer, no tools. `delta` gets the pieces of the answer as they come.
pub fn ask(system: &str, prompt: &str, session: Option<&str>, mut delta: impl FnMut(&str)) -> Result<Reply> {
    if session.is_some_and(|s| !session_ok(s)) {
        bail!("invalid session id");
    }
    find()?;
    let (mut seen, mut reply, mut failure) = (false, None, None);
    let request = json!({ "do": "ask", "system": system, "prompt": prompt, "session": session });
    let errors = talk(&request, |v| {
        seen = true;
        let text = |k: &str| v[k].as_str().map(str::to_string);
        if let Some(d) = text("delta") {
            delta(&d);
        } else if let Some(answer) = text("answer") {
            reply = Some(Reply { answer: answer.trim().into(), session: text("session").filter(|s| session_ok(s)) });
        } else if let Some(e) = text("error") {
            failure = Some(Failure::from_hermes(&e));
        }
    });
    if let Some(r) = reply {
        return Ok(r);
    }
    if let Some(f) = failure {
        return Err(f.into());
    }
    if seen {
        return Err(Failure::from_hermes(errors.unwrap_or_default().trim()).into());
    }
    // The bridge does not fit this copy of Hermes, or stopped before the question was sent.
    log::warn!("the bridge gave no reply; using the command line of Hermes: {}", printable(errors.unwrap_or_default().trim()));
    let r = ask_plain(&format!("{system}\n\n{prompt}"), session)?;
    delta(&r.answer);
    Ok(r)
}

/// Earlier conversations: `history`, `show` or `delete`.
pub fn sessions(action: &str, session: Option<&str>) -> Result<Value> {
    if session.is_some_and(|s| !session_ok(s)) {
        bail!("invalid session id");
    }
    find()?;
    let mut found = None;
    let errors = talk(&json!({ "do": action, "session": session }), |v| found = Some(v))?;
    found.with_context(|| format!("Hermes Agent could not read the conversations: {}", printable(errors.trim())))
}

/// The same through the documented command line, for a Hermes that the bridge does not know.
fn ask_plain(prompt: &str, session: Option<&str>) -> Result<Reply> {
    let mut c = command()?;
    c.args(["chat", "--quiet", "--cli", "--ignore-rules", "--source", "nex", "--toolsets", CHAT_TOOLSET, "--max-turns", "4"]);
    if let Some(s) = session {
        c.args(["--resume", s]);
    }
    let out = c.arg(format!("--query={prompt}")).stdin(Stdio::null()).output().context("cannot start Hermes Agent")?;
    let r = parse_reply(&String::from_utf8_lossy(&out.stdout), &String::from_utf8_lossy(&out.stderr));
    if !out.status.success() || r.answer.is_empty() {
        let e = String::from_utf8_lossy(&out.stderr);
        return Err(Failure::from_hermes(&format!("{}\n{}", r.answer, e.trim())).into());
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
    fn finds_the_model() {
        assert_eq!(model_value("model:\n  provider: custom\n  default: 'a/b'\n", "default").as_deref(), Some("a/b"));
        assert_eq!(model_value("model: gpt\n", "default").as_deref(), Some("gpt"));
        assert_eq!(model_value("model:\n  default: ''\nother:\n  default: x\n", "default"), None);
    }
    #[test]
    fn explains_failures() {
        for (text, kind) in [("HTTP 401: Incorrect API key", "key"), ("HTTP 402: Insufficient Balance", "balance"), ("HTTP 404: no such model", "model"), ("HTTP 429: exceeded your current quota", "balance"),
                             ("HTTP 429: slow down", "busy"), ("HTTP 503: x", "server"), ("Connection error.", "network")] {
            assert_eq!(Failure::from_hermes(text).kind, kind, "{text}");
        }
        assert!(!Failure::from_hermes("x\u{1b}[2J").detail.contains('\u{1b}'));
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
