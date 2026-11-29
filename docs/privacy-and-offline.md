# INTEK-PI: Offline Mode, Privacy Hardening & Data Retention (M8B)

## 1. Dependency & Configuration Network Audit

Every runtime dependency and build/config file was audited for outbound network behavior:

| Layer | Component / Dependency | Audit Result | Action / Control |
|---|---|---|---|
| **Tauri Shell** | `src-tauri/tauri.conf.json` | No updater plugin (`plugins.updater` absent). Strict CSP (`default-src 'self'; connect-src 'self' ipc: http://ipc.localhost http://127.0.0.1:*`). | Locked down + enforced by `test_tauri_config_and_capabilities_lockdown`. |
| **Tauri WebView** | WebView2 (`additionalBrowserArgs`) | Configured with `--proxy-server=http://127.0.0.1:9` (discard port) so any stray browser-originated network request fails immediately. | Verified in `tauri.conf.json`. |
| **Tauri Capabilities** | `src-tauri/capabilities/default.json` | Deny-all by default. Only `core:default` and `dialog:allow-open` are granted. No `http`, `shell`, `fs`, or `updater` plugins. | Enforced by automated test. |
| **Frontend Assets** | `frontend/index.html`, `frontend/dist/` | Zero CDN fonts, scripts, stylesheets, or remote images. System font stack only. | Enforced by `test_frontend_source_and_dist_have_no_remote_asset_urls`. |
| **Charts** | `plotly.js-cartesian-dist-min` (4.3.1) | Pure Cartesian bundle (no mapbox/geo tile fetches, no `cdn.plot.ly` calls). | Bundled locally via Vite; scanned in `frontend/dist/`. |
| **Frontend Telemetry** | `frontend/package.json` | Zero analytics/telemetry packages (no Sentry, Segment, PostHog, GA, Mixpanel). | Audited `package.json` & `dist/`. |
| **Backend Core** | FastAPI, Uvicorn, SQLAlchemy, Pydantic, Pandas, NumPy, PyMuPDF, python-docx, openpyxl, python-calamine, APScheduler, watchdog | Strictly local processing; no phone-home or telemetry. | Audited `pyproject.toml`. |
| **Allowed Egress** | `backend/app/security/egress.py` | Only active when **Offline mode = OFF** and user triggers a connector run. Allowed hosts: `oauth2.googleapis.com`, `www.googleapis.com`, `gmail.googleapis.com`, `sheets.googleapis.com`, `www.googleapis.com/drive`, `bigquery.googleapis.com`, `accounts.google.com`. | Single choke point (`assert_egress_allowed`) blocks all outbound calls when Offline mode is ON. |

---

## 2. Runtime Offline-Mode Verification

Verified on Windows by starting the INTEK-PI backend with `offline_mode = true`, with Gmail and Looker Studio export profiles configured and a scheduled Gmail recipe triggered, while inspecting all TCP connections owned by the backend PID via `Get-NetTCPConnection -OwningProcess <pid>`:

- **Observed non-loopback connections:** `0`
- **Observed connections:** Loopback `127.0.0.1` listener / ephemeral loopback client socket only.
- **Behavior:**
  - `POST /api/v1/gmail/search` -> HTTP `403` (`Offline mode is ON`).
  - Scheduled Gmail recipe -> `status = "skipped_offline"`, zero outbound sockets opened.
  - Local watched-folder processing + Excel/CSV/PDF/HTML report generation -> completes 100% offline.

---

## 3. Data Retention Controls

Available in **Settings → Storage & Data Retention**:

- **Storage visibility:** Shows exact paths, disk sizes, and record counts for:
  - Local SQLite WAL database (`<app_data>/intek_pi.db`)
  - Generated reports (`<app_data>/reports/`)
  - Application logs (`<app_data>/logs/`)
  - Downloaded Gmail attachments (`<app_data>/gmail_attachments/`)
  - Local BI exports (`<app_data>/bi_exports/`)
- **Granular deletion:**
  - Delete processed KPI dataset **per imported file** (`DELETE /api/v1/privacy/processed/file/{import_id}`).
  - Delete **all processed datasets** (`DELETE /api/v1/privacy/processed`).
  - Delete **all generated reports** on disk + report history (`DELETE /api/v1/privacy/reports`).
  - Clear **logs & activity history** (`DELETE /api/v1/privacy/logs`).
- **Delete everything** (`DELETE /api/v1/privacy/everything` with explicit confirmation `"DELETE EVERYTHING"`):
  - Clears all derived database tables and runs `VACUUM`.
  - Removes all files in `reports/`, `gmail_attachments/`, `bi_exports/`, `storage/`, and `tmp/`.
  - Truncates rotating log files.
  - Deletes stored Gmail and Google Export OAuth tokens from the OS credential manager.
  - **Never touches** the user's original source files outside `<app_data>`.

---

## 4. No-Retention Mode

Available in **Settings → Privacy & Offline Mode → No-retention mode**:

- **When enabled:**
  - Files are parsed, cleaned, validated, and computed **in memory**.
  - Reports (Excel, CSV, PDF, interactive HTML) are written to `<app_data>/reports/` as usual.
  - **Not stored in SQLite:** `kpi_records`, `cleaning_logs`, `data_quality_issues`, and `mapping_reviews.sample_rows_json` remain empty (`0` rows / `[]`).
- **What is still recorded by default (and can be turned off):**
  1. **File hashes (`record_file_hashes`, default ON):** SHA-256 hashes in `imported_files` and `automation_run_items` for duplicate detection. Turn OFF to leave zero file-hash rows in SQLite after a run.
  2. **Job history (`record_job_history`, default ON):** Run summaries in `automation_runs`, `report_history`, and `activity_log`. Turn OFF to leave zero run/report/activity rows in SQLite after a run.
  3. **Configuration:** Saved recipes, watched-folder paths, approved column-mapping profiles (column headers only, no employee rows), and app settings remain so automation continues to work.

---

## 5. Local File Protection & SQLCipher Evaluation

### App-Data Directory Permissions (Implemented)
On backend startup, `app.security.permissions.restrict_directory_to_current_user(data_dir)` restricts `<app_data>` to the current OS user:
- **Linux / macOS:** `chmod 0700` on `<app_data>` and its subdirectories.
- **Windows:** `icacls "<data_dir>" /inheritance:r /grant:r "<USER>:(OI)(CI)F"` removing inherited group/other user access.

### Optional Database Encryption (SQLCipher) — Evaluation (Not Implemented Pending Approval)

| Dimension | Assessment |
|---|---|
| **Threat model addressed** | Protects `intek_pi.db` against offline disk theft (unencrypted laptop stolen) or another local administrator reading `<app_data>` directly. Note: OS full-disk encryption (BitLocker on Windows, LUKS on Linux) + user-only ACLs already mitigate most offline theft scenarios. |
| **Licensing** | SQLCipher Community Edition is **BSD-3-Clause** (commercial-compatible). Python bindings: `sqlcipher3` (zlib/MIT) or `pysqlcipher3` (zlib). |
| **Packaging & Build Complexity (High)** | Requires compiling or bundling native SQLCipher + OpenSSL C libraries per OS/arch (Windows MSVC + OpenSSL DLLs, Linux musl/glibc) and ensuring PyInstaller sidecar bundles the exact native `.pyd`/`.so` + DLLs. Standard `sqlite3` ships with Python zero-config. |
| **Key Management** | Database passphrase would be generated as a 256-bit random key and stored in the OS credential manager (`keyring`). **Risk:** if the user clears their OS keyring or migrates `<app_data>` to another machine without exporting the key, the database is permanently unrecoverable (note: since INTEK-PI stores only derived data and originals stay in place, rebuilding is possible, though saved recipes/profiles would be lost unless backed up). |
| **Performance & WAL Compatibility** | SQLCipher supports WAL mode (`PRAGMA journal_mode=WAL`) with ~5–15% read/write overhead — acceptable for 50k–100k rows. |
| **Recommendation** | **Defer unless required by enterprise buyers.** User-only ACLs + OS disk encryption + No-retention mode cover most commercial HR deployments with zero native-build fragility. If you approve enabling SQLCipher, we can implement it behind an opt-in Settings toggle in a dedicated follow-up before M9 packaging. |
