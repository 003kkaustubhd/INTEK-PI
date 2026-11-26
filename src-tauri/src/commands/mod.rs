use crate::backend::{BackendState, BackendStatus};
use std::path::PathBuf;
use tauri::State;

/// App-data directory, remembered so a restart reuses the same folder.
pub struct DataDir(pub PathBuf);

/// The webview polls this until the backend reports `ready`.
#[tauri::command]
pub fn get_backend_info(state: State<'_, BackendState>) -> BackendStatus {
    state.status()
}

/// Stop the backend (if any) and start a new one with a fresh port and token.
#[tauri::command]
pub fn restart_backend(state: State<'_, BackendState>, dir: State<'_, DataDir>) {
    crate::logger::info("backend_restart_requested", "from the UI");
    state.restart(dir.0.clone());
}
