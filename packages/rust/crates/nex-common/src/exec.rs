//! Run helper programs without a shell and with a time limit.
use anyhow::{bail, Context, Result};
use std::{
    io::Read,
    path::PathBuf,
    process::{Command, Stdio},
    time::{Duration, Instant},
};

#[derive(Debug, Clone)]
pub struct Output {
    pub code: i32,
    pub stdout: String,
    pub stderr: String,
}
impl Output {
    pub fn ok(&self) -> bool {
        self.code == 0
    }
}

/// Locate an executable in `PATH` (plus the sbin directories users often lack).
pub fn which(program: &str) -> Option<PathBuf> {
    use std::os::unix::fs::PermissionsExt;
    if program.is_empty() || program.contains('/') {
        return None;
    }
    let path = std::env::var_os("PATH").unwrap_or_default();
    std::env::split_paths(&path)
        .chain(["/usr/sbin", "/sbin"].map(PathBuf::from))
        .filter(|d| d.is_absolute())
        .map(|d| d.join(program))
        .find(|p| p.metadata().is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0))
}

/// Run a program, capturing its output. The C locale keeps output parseable.
pub fn capture(program: &str, args: &[&str], limit: Duration) -> Result<Output> {
    let bin = which(program).with_context(|| format!("{program} is not installed"))?;
    let mut child = Command::new(bin)
        .args(args)
        .env("LC_ALL", "C.UTF-8")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .with_context(|| format!("cannot start {program}"))?;
    let (out, err) = (child.stdout.take().context("no stdout")?, child.stderr.take().context("no stderr")?);
    let reader = |mut s: Box<dyn Read + Send>| {
        std::thread::spawn(move || {
            let mut v = Vec::new();
            let _ = s.read_to_end(&mut v);
            String::from_utf8_lossy(&v).into_owned()
        })
    };
    let out = reader(Box::new(out));
    let err = reader(Box::new(err));
    let start = Instant::now();
    let status = loop {
        if let Some(s) = child.try_wait()? {
            break s;
        }
        if start.elapsed() > limit {
            let _ = child.kill();
            let _ = child.wait();
            bail!("{program} did not finish within {} seconds", limit.as_secs());
        }
        std::thread::sleep(Duration::from_millis(15));
    };
    Ok(Output { code: status.code().unwrap_or(-1), stdout: out.join().unwrap_or_default(), stderr: err.join().unwrap_or_default() })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn captures_output_and_status() {
        let o = capture("sh", &["-c", "echo hi; echo no >&2; exit 3"], Duration::from_secs(5)).unwrap();
        assert_eq!((o.code, o.stdout.as_str(), o.stderr.as_str()), (3, "hi\n", "no\n"));
    }
    #[test]
    fn enforces_the_time_limit() {
        let e = capture("sleep", &["5"], Duration::from_millis(80)).unwrap_err();
        assert!(e.to_string().contains("did not finish"));
    }
    #[test]
    fn rejects_paths_and_missing_programs() {
        assert!(which("../bin/sh").is_none());
        assert!(capture("nex-definitely-missing", &[], Duration::from_secs(1)).is_err());
    }
}
