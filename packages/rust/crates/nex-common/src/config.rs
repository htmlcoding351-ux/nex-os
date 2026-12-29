//! Structured configuration stored at `~/.config/nex/settings.toml`.
use anyhow::{bail, Context, Result};
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};

pub const WALLPAPERS: [&str; 5] = ["nex-cyber-core", "nex-neon-grid", "nex-midnight", "nex-emerald", "nex-minimal"];

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Settings {
    /// Disable compositing, shadows and animations for old hardware.
    pub performance_mode: bool,
    pub wallpaper: String,
    /// `dark` or `light`; selects the wallpaper variant and GTK theme.
    pub variant: String,
    /// Integer interface scale, 1 or 2.
    pub scale: u8,
    /// `system`, `en` or `id`; used from the next login.
    pub language: String,
    pub assistant: Assistant,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Assistant {
    /// Largest file, in KiB, that may be attached to a question.
    pub max_file_kib: u32,
    /// Only answer when the configured model runs on this computer.
    pub offline_only: bool,
}

impl Default for Assistant {
    fn default() -> Self {
        Self { max_file_kib: 64, offline_only: false }
    }
}
impl Default for Settings {
    fn default() -> Self {
        Self { performance_mode: false, wallpaper: WALLPAPERS[0].into(), variant: "dark".into(), scale: 1, language: "system".into(), assistant: Assistant::default() }
    }
}

fn boolean(v: &str) -> Result<bool> {
    match v {
        "true" | "on" | "yes" | "1" => Ok(true),
        "false" | "off" | "no" | "0" => Ok(false),
        _ => bail!("expected on or off, got {v:?}"),
    }
}

impl Settings {
    pub const KEYS: [&'static str; 7] =
        ["performance_mode", "wallpaper", "variant", "scale", "language", "assistant.max_file_kib", "assistant.offline_only"];

    pub fn path() -> PathBuf {
        crate::paths::config_dir().join("settings.toml")
    }

    /// Load settings; a missing file means defaults, a broken one is an error.
    pub fn load(path: &Path) -> Result<Self> {
        let text = match std::fs::read_to_string(path) {
            Ok(t) => t,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Self::default()),
            Err(e) => return Err(e).with_context(|| format!("cannot read {}", path.display())),
        };
        let s: Self = toml::from_str(&text).with_context(|| format!("invalid settings in {}", path.display()))?;
        s.check()?;
        Ok(s)
    }

    fn check(&self) -> Result<()> {
        if !WALLPAPERS.contains(&self.wallpaper.as_str()) {
            bail!("unknown wallpaper {:?}; choose one of {}", self.wallpaper, WALLPAPERS.join(", "));
        }
        if !matches!(self.variant.as_str(), "dark" | "light") {
            bail!("variant must be dark or light");
        }
        if !(1..=2).contains(&self.scale) {
            bail!("scale must be 1 or 2");
        }
        if !matches!(self.language.as_str(), "system" | "en" | "id") {
            bail!("language must be system, en or id");
        }
        // One prompt argument is limited to 128 KiB by the kernel.
        if !(1..=96).contains(&self.assistant.max_file_kib) {
            bail!("assistant.max_file_kib must be between 1 and 96");
        }
        Ok(())
    }

    /// Write atomically so a crash cannot leave a truncated file.
    pub fn save(&self, path: &Path) -> Result<()> {
        self.check()?;
        let dir = path.parent().context("settings path has no parent")?;
        crate::paths::ensure_private_dir(dir)?;
        let tmp = path.with_extension(format!("tmp{}", std::process::id()));
        std::fs::write(&tmp, toml::to_string_pretty(self)?)?;
        std::fs::rename(&tmp, path).with_context(|| format!("cannot write {}", path.display()))
    }

    pub fn get(&self, key: &str) -> Result<String> {
        Ok(match key {
            "performance_mode" => self.performance_mode.to_string(),
            "wallpaper" => self.wallpaper.clone(),
            "variant" => self.variant.clone(),
            "scale" => self.scale.to_string(),
            "language" => self.language.clone(),
            "assistant.max_file_kib" => self.assistant.max_file_kib.to_string(),
            "assistant.offline_only" => self.assistant.offline_only.to_string(),
            _ => bail!("unknown setting {key:?}; known: {}", Self::KEYS.join(", ")),
        })
    }

    /// Set one key; the settings stay unchanged if the value is rejected.
    pub fn set(&mut self, key: &str, value: &str) -> Result<()> {
        let mut next = self.clone();
        match key {
            "performance_mode" => next.performance_mode = boolean(value)?,
            "wallpaper" => next.wallpaper = value.into(),
            "variant" => next.variant = value.into(),
            "scale" => next.scale = value.parse().context("scale must be a number")?,
            "language" => next.language = value.into(),
            "assistant.max_file_kib" => next.assistant.max_file_kib = value.parse().context("expected a number")?,
            "assistant.offline_only" => next.assistant.offline_only = boolean(value)?,
            _ => bail!("unknown setting {key:?}; known: {}", Self::KEYS.join(", ")),
        }
        next.check()?;
        *self = next;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_bad_values_without_changing_state() {
        let mut s = Settings::default();
        for (k, v) in [("wallpaper", "../../etc/passwd"), ("scale", "9"), ("variant", "blue"), ("language", "xx; rm"), ("nope", "1"), ("performance_mode", "maybe")] {
            assert!(s.set(k, v).is_err(), "{k}={v}");
        }
        assert_eq!(s, Settings::default());
        s.set("performance_mode", "on").unwrap();
        assert_eq!(s.get("performance_mode").unwrap(), "true");
    }

    #[test]
    fn every_key_is_readable() {
        for k in Settings::KEYS {
            Settings::default().get(k).unwrap();
        }
    }

    #[test]
    fn round_trips_and_reports_corruption() {
        let dir = std::env::temp_dir().join(format!("nex-cfg-{}", std::process::id()));
        let p = dir.join("settings.toml");
        assert_eq!(Settings::load(&p).unwrap(), Settings::default());
        let mut s = Settings::default();
        s.set("wallpaper", "nex-emerald").unwrap();
        s.save(&p).unwrap();
        assert_eq!(Settings::load(&p).unwrap(), s);
        std::fs::write(&p, "wallpaper = [").unwrap();
        assert!(Settings::load(&p).is_err());
        std::fs::remove_dir_all(dir).unwrap();
    }
}
