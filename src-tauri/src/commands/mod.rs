use crate::backend::{BackendState, BackendStatus};
use std::path::PathBuf;
use std::process::Command;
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

/// Open a generated report's folder in the OS file manager.
/// Restricted strictly to paths inside the app's own `reports/` directory.
#[tauri::command]
pub fn open_report_folder(path: String, dir: State<'_, DataDir>) -> Result<(), String> {
    let reports_root = dir.0.join("reports").canonicalize().map_err(|_| "Reports directory does not exist yet.".to_string())?;
    let target = PathBuf::from(&path).canonicalize().map_err(|_| "Report path not found on disk.".to_string())?;
    if !target.starts_with(&reports_root) {
        return Err("Refused: path is outside the app's reports directory.".to_string());
    }
    #[cfg(target_os = "windows")]
    {
        let mut cmd = Command::new("explorer");
        if target.is_file() {
            cmd.arg(format!("/select,{}", target.display()));
        } else {
            cmd.arg(&target);
        }
        cmd.spawn().map_err(|e| format!("Could not open Explorer: {e}"))?;
    }
    #[cfg(not(target_os = "windows"))]
    {
        let folder = if target.is_file() { target.parent().unwrap_or(&target) } else { &target };
        Command::new("xdg-open").arg(folder).spawn().map_err(|e| format!("Could not open file manager: {e}"))?;
    }
    Ok(())
}

/// Open a user-clicked Looker Studio / Google Sheets / BigQuery URL in the system default browser.
/// Strictly allow-listed to the 4 Google BI/export HTTPS prefixes (never arbitrary URLs or shell commands).
#[tauri::command]
pub fn open_external_url(url: String) -> Result<(), String> {
    const ALLOWED_PREFIXES: &[&str] = &[
        "https://lookerstudio.google.com/",
        "https://datastudio.google.com/",
        "https://docs.google.com/spreadsheets/",
        "https://console.cloud.google.com/bigquery",
    ];
    let trimmed = url.trim();
    if !ALLOWED_PREFIXES.iter().any(|p| trimmed.starts_with(p)) {
        return Err("Refused: URL is not on the allowed export-destination list.".to_string());
    }
    #[cfg(target_os = "windows")]
    {
        // rundll32 url.dll,FileProtocolHandler invokes ShellExecute directly without cmd.exe '&' parsing.
        Command::new("rundll32")
            .args(["url.dll,FileProtocolHandler", trimmed])
            .spawn()
            .map_err(|e| format!("Could not open browser: {e}"))?;
    }
    #[cfg(not(target_os = "windows"))]
    {
        Command::new("xdg-open")
            .arg(trimmed)
            .spawn()
            .map_err(|e| format!("Could not open browser: {e}"))?;
    }
    Ok(())
}

/// Open a generated report file (.html, .pdf, .xlsx, .csv) in the user's default browser/viewer.
/// Strictly restricted to files inside the app's own `reports/` directory.
#[tauri::command]
pub fn open_report_file(path: String, dir: State<'_, DataDir>) -> Result<(), String> {
    let reports_root = dir.0.join("reports").canonicalize().map_err(|_| "Reports directory does not exist yet.".to_string())?;
    let target = PathBuf::from(&path).canonicalize().map_err(|_| "Report file not found on disk.".to_string())?;
    if !target.starts_with(&reports_root) || !target.is_file() {
        return Err("Refused: path is outside the app's reports directory.".to_string());
    }
    let ext = target.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
    if !matches!(ext.as_str(), "html" | "pdf" | "xlsx" | "csv") {
        return Err("Refused: only report files (.html, .pdf, .xlsx, .csv) can be opened.".to_string());
    }
    #[cfg(target_os = "windows")]
    {
        Command::new("rundll32")
            .args(["url.dll,FileProtocolHandler", &target.to_string_lossy()])
            .spawn()
            .map_err(|e| format!("Could not open report: {e}"))?;
    }
    #[cfg(not(target_os = "windows"))]
    {
        Command::new("xdg-open")
            .arg(&target)
            .spawn()
            .map_err(|e| format!("Could not open report: {e}"))?;
    }
    Ok(())
}
