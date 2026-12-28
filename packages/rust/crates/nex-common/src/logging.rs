//! Minimal `log` backend: warnings go to stderr, everything goes to a private file.
use log::{Level, LevelFilter, Log, Metadata, Record};
use std::{fs::File, io::Write, os::unix::fs::OpenOptionsExt, sync::Mutex};

struct Logger {
    file: Mutex<Option<File>>,
    stderr: Level,
}

impl Log for Logger {
    fn enabled(&self, m: &Metadata) -> bool {
        m.level() <= Level::Debug
    }
    fn log(&self, r: &Record) {
        if r.level() <= self.stderr {
            eprintln!("{}: {}", r.level().as_str().to_lowercase(), r.args());
        }
        if let Ok(mut guard) = self.file.lock() {
            if let Some(f) = guard.as_mut() {
                let _ = writeln!(f, "{} {:5} {}", crate::paths::now(), r.level(), r.args());
            }
        }
    }
    fn flush(&self) {}
}

/// Install the logger for `tool`. Logging problems never stop a tool from running.
pub fn init(tool: &str, verbose: bool) {
    let dir = crate::paths::state_dir();
    let file = crate::paths::ensure_private_dir(&dir).ok().and_then(|()| {
        std::fs::OpenOptions::new().create(true).append(true).mode(0o600).open(dir.join(format!("{tool}.log"))).ok()
    });
    let stderr = if verbose { Level::Debug } else { Level::Warn };
    if log::set_boxed_logger(Box::new(Logger { file: Mutex::new(file), stderr })).is_ok() {
        log::set_max_level(LevelFilter::Debug);
    }
}
