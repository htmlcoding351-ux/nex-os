//! Text of PDF and office documents that the user attached.
use anyhow::{bail, Context, Result};
use nex_common::exec;
use std::{fs, os::unix::fs::DirBuilderExt, path::{Path, PathBuf}, time::Duration};

const MAX: u64 = 30 * 1024 * 1024;
const LIMIT: Duration = Duration::from_secs(90);

#[derive(Debug, PartialEq)]
pub enum Kind {
    Pdf,
    Sheet,
    Office,
}

pub fn kind(path: &Path) -> Option<Kind> {
    match path.extension()?.to_str()?.to_ascii_lowercase().as_str() {
        "pdf" => Some(Kind::Pdf),
        "xlsx" | "xls" | "ods" => Some(Kind::Sheet),
        "docx" | "doc" | "odt" | "rtf" | "pptx" | "ppt" | "odp" => Some(Kind::Office),
        _ => None,
    }
}

/// A private directory that disappears again.
struct Temp(PathBuf);
impl Temp {
    fn new() -> Result<Self> {
        let base = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from).filter(|p| p.is_absolute() && p.is_dir()).unwrap_or_else(std::env::temp_dir);
        let dir = base.join(format!("nex-agent-{}-{}", std::process::id(), nex_common::paths::now()));
        // Fails if the name exists, so nobody can prepare it for us.
        fs::DirBuilder::new().mode(0o700).create(&dir)?;
        Ok(Self(dir))
    }
}
impl Drop for Temp {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn pdf(path: &str) -> Result<String> {
    let o = exec::capture("pdftotext", &["-layout", "-enc", "UTF-8", "--", path, "-"], LIMIT)?;
    if !o.ok() {
        bail!("cannot read this PDF: {}", o.stderr.lines().next().unwrap_or("it may have a password"));
    }
    Ok(o.stdout)
}

/// `path` must be canonical, so that it cannot look like an option.
pub fn text(path: &Path, kind: &Kind) -> Result<String> {
    if fs::metadata(path)?.len() > MAX {
        bail!("{} is larger than {} MiB", path.display(), MAX / 1024 / 1024);
    }
    let name = path.to_str().context("the file name is not valid text")?;
    let text = if *kind == Kind::Pdf { pdf(name)? } else {
        let temp = Temp::new()?;
        let dir = temp.0.to_str().context("bad temporary directory")?;
        // Its own profile, because LibreOffice may be open already.
        let profile = format!("-env:UserInstallation=file://{dir}/profile");
        // All sheets of a workbook, each in its own file.
        let to = if *kind == Kind::Sheet { "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,false,false,false,-1" } else { "pdf" };
        let o = exec::capture("soffice", &[&profile, "--headless", "--norestore", "--convert-to", to, "--outdir", &format!("{dir}/out"), name], LIMIT)?;
        let mut files: Vec<_> = fs::read_dir(temp.0.join("out")).into_iter().flatten().flatten().map(|e| e.path()).collect();
        files.sort();
        if files.is_empty() {
            bail!("LibreOffice cannot read {}: {}", path.display(), o.stderr.lines().next().unwrap_or("unknown reason"));
        }
        let mut all = String::new();
        for f in files {
            if *kind == Kind::Sheet {
                all += &format!("## {}\n{}\n", f.file_stem().unwrap_or_default().to_string_lossy(), String::from_utf8_lossy(&fs::read(&f)?));
            } else {
                all += &pdf(f.to_str().context("bad temporary file")?)?;
            }
        }
        all
    };
    // Layout spaces and page breaks only cost room.
    let mut out = String::with_capacity(text.len());
    let mut empty = 0;
    for line in text.replace('\u{c}', "\n").lines().map(str::trim_end) {
        empty = if line.is_empty() { empty + 1 } else { 0 };
        if empty < 2 {
            out += line;
            out.push('\n');
        }
    }
    if out.trim().is_empty() {
        bail!("{} has no text; it may be a scan. Super+Shift+T copies text from a picture on the screen", path.display());
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn knows_documents() {
        assert_eq!(kind(Path::new("/a/Tugas.PDF")), Some(Kind::Pdf));
        assert_eq!(kind(Path::new("/a/nilai.xlsx")), Some(Kind::Sheet));
        assert_eq!(kind(Path::new("/a/main.rs")), None);
    }
}
