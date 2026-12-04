use crate::backend::{BackendState, BackendStatus};
use std::path::{Path, PathBuf};
use std::process::Command;
use tauri::{AppHandle, Manager, State};

/// App-data directory, remembered so a restart reuses the same folder.
pub struct DataDir(pub PathBuf);

/// Return canonicalized directories allowed for report viewing/opening:
/// user-chosen folder (`<data_dir>/reports_dir.txt`), `<Desktop>/INTEK-PI Reports`,
/// and legacy `<app_data>/reports`.
fn allowed_report_roots(app: &AppHandle, data_dir: &Path) -> Vec<PathBuf> {
    let mut roots = Vec::new();
    if let Ok(raw) = std::fs::read_to_string(data_dir.join("reports_dir.txt")) {
        let trimmed = raw.trim();
        if !trimmed.is_empty() {
            if let Ok(canon) = PathBuf::from(trimmed).canonicalize() {
                roots.push(canon);
            }
        }
    }
    if let Ok(desktop) = app.path().desktop_dir() {
        let desktop_reports = desktop.join("INTEK-PI Reports");
        if let Ok(canon) = desktop_reports.canonicalize() {
            if !roots.contains(&canon) {
                roots.push(canon);
            }
        }
    }
    if let Ok(canon) = data_dir.join("reports").canonicalize() {
        if !roots.contains(&canon) {
            roots.push(canon);
        }
    }
    roots
}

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
/// Restricted strictly to paths inside `<Desktop>/INTEK-PI Reports` or `<app_data>/reports`.
#[tauri::command]
pub fn open_report_folder(app: AppHandle, path: String, dir: State<'_, DataDir>) -> Result<(), String> {
    let allowed = allowed_report_roots(&app, &dir.0);
    if allowed.is_empty() {
        return Err("Reports directory does not exist yet.".to_string());
    }
    let target = PathBuf::from(&path).canonicalize().map_err(|_| "Report path not found on disk.".to_string())?;
    if !allowed.iter().any(|root| target.starts_with(root)) {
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
/// Strictly restricted to files inside `<Desktop>/INTEK-PI Reports` or `<app_data>/reports`.
#[tauri::command]
pub fn open_report_file(app: AppHandle, path: String, dir: State<'_, DataDir>) -> Result<(), String> {
    let allowed = allowed_report_roots(&app, &dir.0);
    if allowed.is_empty() {
        return Err("Reports directory does not exist yet.".to_string());
    }
    let target = PathBuf::from(&path).canonicalize().map_err(|_| "Report file not found on disk.".to_string())?;
    if !allowed.iter().any(|root| target.starts_with(root)) || !target.is_file() {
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

/// Launch a SHA-256-verified update installer stored strictly inside `<app_data>/updates/`
/// and exit INTEK-PI gracefully so the installer can upgrade in place without file locks.
#[tauri::command]
pub fn launch_verified_installer(app: AppHandle, path: String, dir: State<'_, DataDir>) -> Result<(), String> {
    let updates_root = dir
        .0
        .join("updates")
        .canonicalize()
        .map_err(|_| "Updates directory does not exist.".to_string())?;
    let target = PathBuf::from(&path)
        .canonicalize()
        .map_err(|_| "Downloaded installer not found on disk.".to_string())?;
    if !target.starts_with(&updates_root) || !target.is_file() {
        return Err("Refused: installer must be inside INTEK-PI's verified updates folder.".to_string());
    }
    let ext = target.extension().and_then(|e| e.to_str()).unwrap_or("").to_ascii_lowercase();
    #[cfg(target_os = "windows")]
    {
        if !matches!(ext.as_str(), "exe" | "msi") {
            return Err("Refused: only .exe or .msi installers can be launched on Windows.".to_string());
        }
        if ext == "msi" {
            Command::new("msiexec")
                .args(["/i", &target.to_string_lossy()])
                .spawn()
                .map_err(|e| format!("Could not launch MSI installer: {e}"))?;
        } else {
            Command::new(&target)
                .spawn()
                .map_err(|e| format!("Could not launch installer: {e}"))?;
        }
        crate::logger::info("update_installer_launched", "exiting for in-place upgrade");
        app.exit(0);
    }
    #[cfg(not(target_os = "windows"))]
    {
        if !matches!(ext.as_str(), "deb" | "appimage") {
            return Err("Refused: only .deb or .AppImage installers can be opened on Linux.".to_string());
        }
        Command::new("xdg-open")
            .arg(&target)
            .spawn()
            .map_err(|e| format!("Could not open installer: {e}"))?;
    }
    Ok(())
}
