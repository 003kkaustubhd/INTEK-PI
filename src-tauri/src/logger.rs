//! Minimal structured logger for the shell: `key=value` lines in a rotating file in the
//! app-data directory. Never pass tokens, paths to user files, or personal data here.

use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_BYTES: u64 = 1_000_000;
const KEEP: u32 = 3;

static LOG_FILE: OnceLock<Mutex<PathBuf>> = OnceLock::new();

pub fn init(log_dir: PathBuf) {
    let _ = fs::create_dir_all(&log_dir);
    let _ = LOG_FILE.set(Mutex::new(log_dir.join("shell.log")));
}

fn rotate(path: &PathBuf) {
    if fs::metadata(path).map(|m| m.len() < MAX_BYTES).unwrap_or(true) {
        return;
    }
    for i in (1..KEEP).rev() {
        let from = path.with_extension(format!("log.{i}"));
        let to = path.with_extension(format!("log.{}", i + 1));
        let _ = fs::rename(from, to);
    }
    let _ = fs::rename(path, path.with_extension("log.1"));
}

pub fn log(level: &str, event: &str, detail: &str) {
    let ts = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    // Strip newlines so one event is always one line.
    let detail = detail.replace(['\n', '\r'], " ");
    let line = format!("ts={ts} level={level} event={event} detail=\"{detail}\"\n");
    eprint!("[shell] {line}");
    if let Some(lock) = LOG_FILE.get() {
        if let Ok(path) = lock.lock() {
            rotate(&path);
            if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(&*path) {
                let _ = f.write_all(line.as_bytes());
            }
        }
    }
}

pub fn info(event: &str, detail: &str) {
    log("info", event, detail);
}

pub fn error(event: &str, detail: &str) {
    log("error", event, detail);
}
