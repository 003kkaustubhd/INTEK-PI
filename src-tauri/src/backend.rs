//! Backend process management: spawn, readiness handshake, supervision, shutdown.
//!
//! Security model
//! * Token: 32 random bytes from the OS CSPRNG, new every launch, passed to the backend
//!   through the environment (not argv) and to the webview through IPC only.
//! * Port: chosen by the backend (binds 127.0.0.1:0) and reported on stdout.
//! * Lifetime: we keep the child's stdin open; the backend exits when it closes, so a
//!   crashed or force-closed shell cannot leave an orphan backend behind.

use crate::logger;
use serde::Serialize;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

const READY_PREFIX: &str = "KPI_BACKEND_READY";
const STARTUP_TIMEOUT: Duration = Duration::from_secs(40);

#[derive(Clone, Serialize)]
#[serde(tag = "state", rename_all = "camelCase")]
pub enum BackendStatus {
    Starting,
    #[serde(rename_all = "camelCase")]
    Ready { base_url: String, token: String },
    Failed { error: String },
}

struct Running {
    child: Child,
    _stdin: Option<ChildStdin>, // held open on purpose; dropping it tells the backend to exit
    generation: u64,
}

#[derive(Default)]
struct Inner {
    status: Mutex<Option<BackendStatus>>,
    running: Mutex<Option<Running>>,
    generation: Mutex<u64>,
}

#[derive(Clone, Default)]
pub struct BackendState(Arc<Inner>);

impl BackendState {
    pub fn status(&self) -> BackendStatus {
        self.0.status.lock().unwrap().clone().unwrap_or(BackendStatus::Starting)
    }

    fn set(&self, s: BackendStatus) {
        *self.0.status.lock().unwrap() = Some(s);
    }

    pub fn shutdown(&self) {
        if let Some(mut r) = self.0.running.lock().unwrap().take() {
            logger::info("backend_stopping", "closing stdin for graceful exit");
            drop(r._stdin.take()); // graceful: backend sees EOF and stops
            for _ in 0..20 {
                if matches!(r.child.try_wait(), Ok(Some(_))) {
                    logger::info("backend_stopped", "exited gracefully");
                    return;
                }
                thread::sleep(Duration::from_millis(100));
            }
            let _ = r.child.kill(); // then make sure
            let _ = r.child.wait();
            logger::info("backend_stopped", "killed after grace period");
        }
    }

    /// Stop whatever is running and start a fresh backend.
    pub fn restart(&self, data_dir: PathBuf) {
        self.shutdown();
        self.set(BackendStatus::Starting);
        start(self.clone(), data_dir);
    }
}

fn new_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| format!("cannot generate token: {e}"))?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// Dev: the managed Python process from `backend/.venv` (run `uv sync` once).
/// Prod: the packaged PyInstaller `intek-pi-backend` sidecar placed beside the main executable.
fn backend_command() -> Result<Command, String> {
    if !cfg!(debug_assertions) {
        let exe_dir = std::env::current_exe()
            .map_err(|e| format!("cannot locate executable directory: {e}"))?
            .parent()
            .ok_or("executable has no parent directory")?
            .to_path_buf();
        let backend_name = if cfg!(windows) {
            "intek-pi-backend.exe"
        } else {
            "intek-pi-backend"
        };
        let worker_name = if cfg!(windows) {
            "intek-pi-worker.exe"
        } else {
            "intek-pi-worker"
        };
        let sidecar = exe_dir.join(backend_name);
        if !sidecar.is_file() {
            return Err(format!(
                "Packaged backend sidecar not found at {}. Reinstall INTEK-PI.",
                sidecar.display()
            ));
        }
        let mut cmd = Command::new(&sidecar);
        cmd.current_dir(&exe_dir);
        let worker = exe_dir.join(worker_name);
        if worker.is_file() {
            cmd.env("INTEK_WORKER_BIN", worker);
        }
        return Ok(cmd);
    }
    let backend_dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("backend");
    let python = std::env::var_os("KPI_BACKEND_PYTHON").map(PathBuf::from).unwrap_or_else(|| {
        if cfg!(windows) {
            backend_dir.join(".venv").join("Scripts").join("python.exe")
        } else {
            backend_dir.join(".venv").join("bin").join("python")
        }
    });
    if !python.exists() {
        return Err(format!(
            "Backend Python not found at {}. Run `uv sync` in the backend folder.",
            python.display()
        ));
    }
    let mut cmd = Command::new(python);
    cmd.args(["-m", "app"]).current_dir(&backend_dir);
    Ok(cmd)
}

pub fn start(state: BackendState, data_dir: PathBuf) {
    thread::spawn(move || {
        let generation = {
            let mut g = state.0.generation.lock().unwrap();
            *g += 1;
            *g
        };
        match launch(&state, &data_dir, generation) {
            Ok(status) => {
                state.set(status);
                supervise(state.clone(), generation);
            }
            Err(error) => {
                logger::error("backend_start_failed", &error);
                state.set(BackendStatus::Failed { error });
            }
        }
    });
}

/// Notices if the backend dies after it was ready, so the UI can say so.
fn supervise(state: BackendState, generation: u64) {
    thread::spawn(move || loop {
        thread::sleep(Duration::from_millis(1000));
        let mut guard = state.0.running.lock().unwrap();
        match guard.as_mut() {
            Some(r) if r.generation == generation => {
                if let Ok(Some(exit)) = r.child.try_wait() {
                    *guard = None;
                    drop(guard);
                    let msg = format!("The backend stopped unexpectedly ({exit}).");
                    logger::error("backend_crashed", &msg);
                    state.set(BackendStatus::Failed { error: msg });
                    return;
                }
            }
            _ => return, // replaced or shut down on purpose
        }
    });
}

fn launch(state: &BackendState, data_dir: &Path, generation: u64) -> Result<BackendStatus, String> {
    let token = new_token()?;
    let mut cmd = backend_command()?;
    cmd.env("KPI_API_TOKEN", &token)
        .env("KPI_DATA_DIR", data_dir)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }

    logger::info("backend_starting", "spawning backend process");
    let mut child = cmd.spawn().map_err(|e| format!("cannot start backend: {e}"))?;
    let stdin = child.stdin.take();
    let stdout = child.stdout.take().ok_or("no stdout")?;
    let stderr = child.stderr.take().ok_or("no stderr")?;

    // Drain stderr so the pipe never fills. The backend writes its own redacted log file.
    thread::spawn(move || for _ in BufReader::new(stderr).lines().map_while(Result::ok) {});

    let (tx, rx) = mpsc::channel::<String>();
    thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            let _ = tx.send(line);
        }
    });

    *state.0.running.lock().unwrap() = Some(Running { child, _stdin: stdin, generation });

    let deadline = Instant::now() + STARTUP_TIMEOUT;
    loop {
        let left = deadline.saturating_duration_since(Instant::now());
        match rx.recv_timeout(left) {
            Ok(line) => {
                if let Some(rest) = line.strip_prefix(READY_PREFIX) {
                    let v: serde_json::Value =
                        serde_json::from_str(rest.trim()).map_err(|e| format!("bad ready line: {e}"))?;
                    let port = v["port"].as_u64().ok_or("ready line has no port")?;
                    logger::info("backend_ready", &format!("listening on 127.0.0.1:{port}"));
                    return Ok(BackendStatus::Ready {
                        base_url: format!("http://127.0.0.1:{port}"),
                        token,
                    });
                }
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {
                state.shutdown();
                return Err("The backend did not become ready in time.".into());
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                state.shutdown();
                return Err("The backend exited before it was ready. See backend.log in the app data folder.".into());
            }
        }
    }
}
