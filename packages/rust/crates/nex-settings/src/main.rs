//! Reads, validates, stores and applies NEX OS desktop settings.
use anyhow::{bail, Context, Result};
use clap::{Parser, Subcommand};
use nex_common::{config::Settings, exec, i18n::tr};
use std::{path::{Path, PathBuf}, time::Duration};

#[derive(Parser)]
#[command(version, about = "Change NEX OS settings")]
struct Cli {
    #[command(subcommand)]
    cmd: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Show every setting
    List,
    /// Show one setting
    Get { key: String },
    /// Change one setting and apply it to the running desktop
    Set { key: String, value: String },
    /// Turn performance mode on or off, whichever it is not
    TogglePerformance,
    /// Show or change the taskbar: pill, dual, edge or classic
    Taskbar { name: Option<String> },
    /// Show or change the blur behind the taskbar: on or off
    Blur { state: Option<String> },
    /// Apply the stored settings to the running desktop
    Apply,
}

const TASKBAR: &str = "/usr/lib/nex/taskbar";
const WALLPAPER_DIR: &str = "/usr/share/backgrounds/nex";

/// The smallest shipped height that still covers the screen.
fn best_size(height: u32) -> &'static str {
    match height {
        0..=768 => "1366x768",
        769..=1200 => "1920x1080",
        1201..=1600 => "2560x1440",
        _ => "3840x2160",
    }
}

fn wallpaper_path(s: &Settings, height: u32) -> PathBuf {
    Path::new(WALLPAPER_DIR).join(&s.wallpaper).join(format!("{}-{}-{}.png", s.wallpaper, s.variant, best_size(height)))
}

fn run(program: &str, args: &[&str]) -> Result<String> {
    let o = exec::capture(program, args, Duration::from_secs(8))?;
    if !o.ok() {
        bail!("{program} failed: {}", o.stderr.trim());
    }
    Ok(o.stdout)
}

/// Heights of the active outputs; the tallest decides which render is used.
fn screen_height() -> u32 {
    let text = run("xrandr", &["--current"]).unwrap_or_default();
    parse_heights(&text).into_iter().max().unwrap_or(1080)
}

fn outputs(text: &str) -> Vec<(&str, u32)> {
    text.lines()
        .filter(|l| l.contains(" connected"))
        .filter_map(|l| {
            let mode = l.split_whitespace().find(|w| w.contains('x') && w.contains('+'))?;
            let h = mode.split_once('x')?.1.split('+').next()?.parse().ok()?;
            Some((l.split_whitespace().next()?, h))
        })
        .collect()
}
fn parse_heights(text: &str) -> Vec<u32> {
    outputs(text).into_iter().map(|o| o.1).collect()
}

fn xfconf(channel: &str, prop: &str, kind: &str, value: &str) -> Result<()> {
    run("xfconf-query", &["-c", channel, "-p", prop, "-n", "-t", kind, "-s", value]).map(drop)
}

fn apply_xfce(s: &Settings, wall: &str) -> Result<()> {
    let light = s.variant == "light";
    // The wallpaper is first: it is what people see, and a later step can be slow or fail.
    let mut props: Vec<String> = run("xfconf-query", &["-c", "xfce4-desktop", "-l"])
        .unwrap_or_default()
        .lines()
        .filter(|l| l.ends_with("/last-image"))
        .map(str::to_string)
        .collect();
    let xr = run("xrandr", &["--current"]).unwrap_or_default();
    for (name, _) in outputs(&xr) {
        for ws in 0..4 {
            props.push(format!("/backdrop/screen0/monitor{name}/workspace{ws}/last-image"));
        }
    }
    props.sort();
    props.dedup();
    for p in props {
        xfconf("xfce4-desktop", &p, "string", wall)?;
        // 5 = zoomed: fills the screen without changing the aspect ratio
        xfconf("xfce4-desktop", &p.replace("/last-image", "/image-style"), "int", "5")?;
    }
    // With the blur on, picom draws the windows instead of xfwm4.
    let blur = !s.performance_mode && Settings::path().with_file_name("taskbar-blur").exists();
    if s.performance_mode {
        sync_blur()?;
    }
    xfconf("xfwm4", "/general/use_compositing", "bool", if s.performance_mode || blur { "false" } else { "true" })?;
    if blur {
        sync_blur()?;
    }
    xfconf("xsettings", "/Gtk/EnableAnimations", "bool", if s.performance_mode { "false" } else { "true" })?;
    xfconf("xsettings", "/Net/ThemeName", "string", if light { "Adwaita" } else { "NEX-Cyber" })?;
    xfconf("xsettings", "/Net/IconThemeName", "string", if light { "Papirus-Light" } else { "NEX-Cyber" })?;
    xfconf("xfwm4", "/general/theme", "string", if light { "Default" } else { "NEX-Cyber" })?;
    xfconf("xsettings", "/Gdk/WindowScalingFactor", "int", &s.scale.to_string())?;
    // Firefox and other portal users take light or dark from here.
    gset("org.gnome.desktop.interface", "color-scheme", if light { "prefer-light" } else { "prefer-dark" })?;
    Ok(())
}

fn sync_blur() -> Result<()> {
    if !Path::new(TASKBAR).exists() {
        return Ok(());
    }
    let done = std::process::Command::new(TASKBAR).arg("--sync").status().context("cannot start the taskbar tool")?;
    if done.success() { Ok(()) } else { bail!("the blur could not be changed") }
}

fn gset(schema: &str, key: &str, value: &str) -> Result<()> {
    run("gsettings", &["set", schema, key, value]).map(drop)
}

fn apply(s: &Settings) -> Result<()> {
    let wall = wallpaper_path(s, screen_height());
    if !wall.is_file() {
        bail!("wallpaper is missing: {}", wall.display());
    }
    let wall = wall.to_string_lossy();
    let uri = format!("file://{wall}");
    let anim = if s.performance_mode { "false" } else { "true" };
    let scheme = if s.variant == "light" { "prefer-light" } else { "prefer-dark" };
    let desktop = std::env::var("XDG_CURRENT_DESKTOP").unwrap_or_default().to_uppercase();
    match desktop.as_str() {
        d if d.contains("XFCE") => apply_xfce(s, &wall),
        d if d.contains("MATE") => {
            gset("org.mate.background", "picture-filename", &wall)?;
            gset("org.mate.background", "picture-options", "zoom")?;
            gset("org.mate.Marco.general", "compositing-manager", anim)
        }
        d if d.contains("CINNAMON") => {
            gset("org.cinnamon.desktop.background", "picture-uri", &uri)?;
            gset("org.cinnamon.desktop.interface", "enable-animations", anim)
        }
        d if d.contains("GNOME") => {
            gset("org.gnome.desktop.background", "picture-uri", &uri)?;
            gset("org.gnome.desktop.background", "picture-uri-dark", &uri)?;
            gset("org.gnome.desktop.interface", "color-scheme", scheme)?;
            gset("org.gnome.desktop.interface", "enable-animations", anim)
        }
        d if d.contains("KDE") => run("plasma-apply-wallpaperimage", &[&wall]).map(drop),
        _ => bail!("settings are saved, but this desktop ({desktop:?}) cannot be changed live"),
    }
}

/// Becomes the taskbar tool; returns only when that fails.
fn taskbar(args: Vec<String>) -> Result<()> {
    use std::os::unix::process::CommandExt;
    Err(std::process::Command::new(TASKBAR).args(args).exec()).context("the taskbar can only be changed on the XFCE desktop")
}

fn main() -> Result<()> {
    nex_common::logging::init("nex-settings", false);
    let path = Settings::path();
    let mut s = Settings::load(&path)?;
    match Cli::parse().cmd {
        Cmd::List => {
            for k in Settings::KEYS {
                println!("{k} = {}", s.get(k)?);
            }
        }
        Cmd::Get { key } => println!("{}", s.get(&key)?),
        Cmd::Set { key, value } => {
            s.set(&key, &value)?;
            s.save(&path)?;
            log::info!("set {key}={value}");
            if key == "language" {
                println!("{}", tr("The new language is used after you log in again.", "Bahasa baru dipakai setelah kamu login ulang."));
            } else if !key.starts_with("assistant.") {
                apply(&s).context("saved, but not applied")?;
            }
        }
        Cmd::TogglePerformance => {
            s.performance_mode = !s.performance_mode;
            s.save(&path)?;
            println!("{} {}", tr("performance mode is", "mode performa"), if s.performance_mode { tr("on", "menyala") } else { tr("off", "mati") });
            apply(&s).context("saved, but not applied")?;
        }
        Cmd::Taskbar { name } => {
            return taskbar(name.into_iter().collect());
        }
        Cmd::Blur { state } => {
            return taskbar(std::iter::once("--blur".to_string()).chain(state).collect());
        }
        Cmd::Apply => apply(&s)?,
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn picks_a_render_that_covers_the_screen() {
        assert_eq!(best_size(768), "1366x768");
        assert_eq!(best_size(1080), "1920x1080");
        assert_eq!(best_size(1440), "2560x1440");
        assert_eq!(best_size(2160), "3840x2160");
    }
    #[test]
    fn reads_output_heights() {
        let t = "eDP-1 connected primary 1366x768+0+0 (normal)\nHDMI-1 connected 2560x1440+1366+0\nVGA-1 disconnected\n";
        assert_eq!(parse_heights(t), [768, 1440]);
        assert!(parse_heights("").is_empty());
    }
    #[test]
    fn wallpaper_paths_match_the_package() {
        let p = wallpaper_path(&Settings::default(), 1080);
        assert_eq!(p.to_str(), Some("/usr/share/backgrounds/nex/nex-cyber-core/nex-cyber-core-dark-1920x1080.png"));
    }
}
