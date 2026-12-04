//! Thin Rust shell: starts and supervises the Python backend, hands the webview the
//! connection details. No business logic lives here.

mod backend;
mod commands;
mod logger;

use tauri::{Manager, RunEvent};

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(backend::BackendState::default())
        .setup(|app| {
            let data_dir = app.path().app_data_dir()?;
            std::fs::create_dir_all(&data_dir)?;
            logger::init(data_dir.join("logs"));
            logger::info("shell_started", "INTEK-PI shell starting");
            app.manage(commands::DataDir(data_dir.clone()));
            backend::start(app.state::<backend::BackendState>().inner().clone(), data_dir);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_backend_info,
            commands::restart_backend,
            commands::open_report_folder,
            commands::open_external_url,
            commands::open_report_file,
            commands::launch_verified_installer
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            handle.state::<backend::BackendState>().shutdown();
            logger::info("shell_exit", "shell exiting");
        }
    });
}
