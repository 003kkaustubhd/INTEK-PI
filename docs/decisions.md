# Decisions (owner-approved choices)

## 2026-11-26: Free-version path adopted
Owner decision: build and run the product at **zero cost** for now. Paid items are deferred until real customers exist.

**In scope (free):**
- Whole local pipeline: import, extraction, KPI engine, reports (CSV/Excel/PDF), offline dashboards.
- Watched folders (M6A).
- Gmail (M6B) in Google Cloud **Testing mode** for development and pilots, with a **configurable OAuth client** (bring-your-own client later). Weekly re-login accepted for now.
- Exports: local files, local SQLite, and Looker Studio via **Google Sheets** with the Linking API button. Manual CSV upload as fallback.
- Distribution: unsigned builds for pilots; docs and privacy page on GitHub Pages.
- Replace PyMuPDF (AGPL) with free permissive libraries (pdfplumber; pypdfium2 if verified).

**Deferred (cost money or need approval):**
- Google restricted-scope verification and any CASA assessment.
- BigQuery export (needs a billing-enabled project).
- Windows code-signing certificate.
- Power BI Service, Tableau Cloud, Qlik, Zoho integrations.
- Custom domain.

**Still awaiting explicit owner answers** (see end of M0 report): PyInstaller acceptance, extra packages (XlsxWriter, pyarrow, RapidOCR), aggregated-by-default cloud exports, Looker Studio template ownership, Gmail customer type.

## 2026-11-26: Approvals
- **PyMuPDF replaced** by permissive libraries (pdfplumber; pypdfium2 if verified). PyMuPDF is not used.
- **PyInstaller accepted** as a build-time tool (GPL-2.0 with commercial-use exception; never modify or redistribute it).
- **Base: clean `create-tauri-app` React-TS scaffold plus libraries, no fork.** Sidecar templates (fudanglp MIT, dieharders Apache-2.0) are reading references only; any copied fragment keeps its notice and is logged in `licenses.md`. The unlicensed `guilhermeprokisch` template is never copied.

## Status
M0 complete. M1 started on owner instruction ("start from the clean scaffold").

## 2026-11-26: M1 findings that need an owner decision
- **WebView2 phones Microsoft.** With Chromium update, sync and background-networking flags disabled and a dead proxy set, the Windows WebView2 *browser process* still holds two HTTPS connections to a Microsoft-owned address (40.104.x.x:443, different address each run). Chromium's own network log shows the page never makes external requests (only localhost:1420, 127.0.0.1:<backend>, ipc.localhost), so this traffic is made by the runtime outside the page's network stack. Destination service not identified. The Rust shell and Python backend make no external connections. Decision needed: see the M1 report.
- Closing the window could not be automated from the tooling session (no access to the interactive desktop). The shutdown mechanism is covered by an automated process-level test instead.

## 2026-11-26: WebView2 outbound traffic, investigation result
- **Destination (likely):** the connection's address matched one of the A records of substrate.office.com (Microsoft 365 backend) when resolved on the same machine. Evidence is an address match only; other Microsoft hosts share ranges, so treat it as probable, not proven. The runtime opens two HTTPS connections from the *browser* process shortly after the first page loads.
- **Not controllable by arguments:** it persisted unchanged with (A) our hardening flags, (B) additionally disabling identity, SSO, Edge-services and suggestion features, and (C) additionally a resolver rule that fails DNS for every host except localhost. Variant C would have stopped any traffic going through Chromium's network stack, so this traffic does not use it. It also never appears in Chromium's own net log.
- **Proven:** our Rust shell and Python backend make no external connections; the page makes none; the app starts and works normally (backend ready, UI healthy).
- **Open decision for the owner:** accept and document it (Windows runtime behaviour, no app data involved) or require a per-machine firewall block. A per-program block of msedgewebview2.exe also affects every other WebView2 app on the PC.
- **How to test it yourself:** scripts/strict-network-test.ps1 (Administrator PowerShell). See README, "Strict network test".

## 2026-11-26: Owner decision on WebView2 outbound traffic: Option 1 (accept and document)
The Windows WebView2 runtime may contact Microsoft (probably substrate.office.com) as part of its own operation. It cannot be switched off with browser arguments, no application data passes through it, and the app's own code (shell, backend, page) makes no external connections. Accepted as a known exception to the "no phone-home dependency" rule. Required wording for privacy docs: *"INTEK-PI makes no network connections of its own while Offline mode is on. Windows' built-in browser component (WebView2) may contact Microsoft as part of its normal operation; no INTEK-PI data is sent through it."* Revisit if a customer requires a firewall block or if Linux (WebKitGTK) testing shows different behavior.

## 2026-11-26: PDF library for M2
The M2 prompt names PyMuPDF, which is AGPL-3.0. The owner already approved replacing it (see above). M2 therefore uses pdfplumber (text and tables) and pypdfium2 (page rendering for OCR). PyMuPDF is not used.

## 2026-11-29: M2 notes
- Import API (`/api/v1/imports`): the app references files where they are, hashes them (SHA-256) and stores only a summary (table names, shapes, warning codes) in SQLite. Identical content is imported once. Originals are never copied, moved or modified; deleting an import record never deletes the file.
- Preview re-reads the original and refuses (409) if the file changed since import.
- JSON objects with arrays plus loose fields: small objects become one-row tables and remaining scalars go to an `other_fields` table, so nothing is dropped.
- **Tesseract is now installed on the development machine** and the OCR tests (scanned PDF, PNG) pass against the sample files. Without Tesseract, scanned pages are reported (`SCANNED_PAGES_SKIPPED`) and images are rejected with an install hint; nothing is silently dropped.
- Dev-only packages added (flagged): `reportlab`, `xlwt` (sample-file generator).
- Document Manager UI: supports native **Browse files** (`tauri-plugin-dialog` 2.8.4, MIT OR Apache-2.0, owner-approved, restricted to `dialog:allow-open`), drag-and-drop (Tauri reports the real path), and pasted paths. Covered by automated frontend tests and live desktop end-to-end verification.

## 2026-11-29: M3 KPI Engine notes
- Canonical schema documented in `docs/canonical-schema.md`.
- Column detection combines exact/alias matching, fuzzy matching (`difflib.SequenceMatcher`), and value-type checks into a `[0, 1]` confidence score. Reusable mapping profiles are keyed by layout fingerprint (`header_row` + normalized headers).
- Auto-accept for new layouts (`auto_accept_mappings`) is **OFF by default**; new layouts are flagged for one-time user review in Data Processing, and once approved become reusable profiles applied automatically.
- Safe formula engine (`backend/app/analytics/formulas.py`) uses Python's `ast.parse(..., mode="eval")` with a strict AST node & identifier whitelist (`Actual`, `Target`, `abs`, `min`, `max`, `round`); `eval` and `exec` are never used.
- No new third-party dependencies were added for M3 (implemented with stdlib + existing SQLAlchemy/Pydantic/React stack).
## 2026-11-29: M4 Reporting notes
- Excel workbooks (`openpyxl`) produce all 8 required sheets (`Raw_Data`, `Cleaned_Data`, `Employee_Summary`, `Department_Summary`, `KPI_Analysis`, `Monthly_Trends`, `Dashboard_Data`, `Data_Quality_Report`) with frozen headers, AutoFilter, conditional formatting, totals formulas (`=SUM`/`=AVERAGE`), formula-injection escaping on untrusted text cells, and automatic `write_only=True` streaming for datasets > 5,000 rows (verified on 50,000 rows).
- CSV bundle export supports UTF-8 with BOM (`utf-8-sig`, default on for Excel) and plain UTF-8.
- PDF executive summary reports use `reportlab` (BSD, promoted from `samples` dev group to main dependencies).
- `open_report_folder` Tauri command strictly validates that the canonicalized target path is inside `<app_data>/reports` before invoking Explorer/`xdg-open`.
- Workbook openability and formula recalculation (`=SUM`/`=AVERAGE`) verified via headless Microsoft Excel (COM) on Windows (and supports LibreOffice `soffice --headless` when installed).

## 2026-11-29: M5 Dashboards notes
- Pre-aggregated backend API (`backend/app/analytics/dashboard.py`, `backend/app/api/dashboards.py`) computes KPI cards, target vs actual, employee rankings (capped at top 25), department comparison, monthly trends, quarterly comparison, department × KPI heatmap, performance distribution bins, and employee drill-down so 50k+ row datasets return compact payloads (< 60 KB in < 1s).
- Frontend uses `plotly.js-cartesian-dist-min` 4.3.1 (MIT, 1.39 MB minimal cartesian bundle supporting bar, line/scatter, heatmap, histogram) with zero external CDN/network calls, light/dark theme reactivity, per-chart PNG export, and session-persisted filters (`sessionStorage`).
- Standalone interactive HTML report export (`backend/app/reporting/html_dashboard.py`) embeds the local `plotly-cartesian.min.js` bundle and pre-aggregated JSON inline into one self-contained `.html` file recorded in `report_history`, with zero external `<script>`/`<link>` URLs.
- Tauri CSP `img-src` updated from `'self' data:` to `'self' data: blob:` so offline PNG chart exports work cleanly across WebView2 and WebKitGTK without relaxing any network rules.

## 2026-11-29: M6A Local Folder Import notes
- Uses `watchdog` 7.1.1 (Apache-2.0) plus a 15s periodic fallback rescan inside `FolderWatcherManager` to detect new/changed files and recover automatically if a watched folder (e.g. network drive) disappears and reappears.
- `FileStabilityTracker` debounces changes and requires `(size_bytes, mtime_ns)` to remain unchanged for `1.5s` plus a read-only open check before hashing or queuing, preventing half-copied or locked files from being read early.
- In-place by default: originals are never modified, moved, or deleted; an optional per-folder `copy_to_storage` toggle is **OFF by default**.
- Idempotent `ingest(file, ...)` entry point in `backend/app/importers/watcher.py` provides the M6A -> M7 hand-off; until M7 automation, Document Manager's manual **Process** / **Process pending** buttons call it. Zero network access.

## 2026-11-29: M6B Gmail Connector decision & implementation notes
- **Owner decision (M6B Gate):** Approved **Option A** — configurable BYO OAuth Desktop client (`gmail.readonly`, loopback redirect + PKCE, OS credential manager via `keyring`), with zero client secrets committed to Git.
- Strictly inbound read-only (`https://www.googleapis.com/auth/gmail.readonly`): never sends, modifies, labels, or deletes mail. Inactive until the user connects an account, and every outbound call enforces `check_egress` (blocked whenever Offline mode is ON).
- Exposes resumable, idempotent `GmailService.search(...)` and `GmailService.fetch_attachments(...)` entry points for M7 unattended automation; until M7, Email Manager's manual Search / Download / Ingest controls call them.
- Resilience: exponential backoff on HTTP 429 / 5xx; expired or revoked tokens (`RefreshError` / 401) mark status as `needs_reauth` with a clear reconnect prompt; Disconnect revokes the token best-effort and wipes local credentials from `keyring`.

## 2026-11-29: M7 End-to-End Automation notes
- Versioned automation recipes (`automation_recipes` + `automation_recipe_versions`) run through a 7-stage resumable orchestrator (`fetch -> extract -> map -> validate -> compute -> report -> export`) with per-stage persistence in SQLite WAL mode.
- Always-on background worker (`python -m app.scheduler.worker --data-dir <dir>`) uses APScheduler 3.11.3 with `coalesce=True`, `misfire_grace_time=86400` (sleep/wake/reboot catch-up), `max_instances=1`, and a cross-platform `SingleInstanceLock`.
- OS service registration (`backend/app/scheduler/os_service.py` + `scripts/install-worker-linux.sh`): Windows uses user-level Task Scheduler (`ONLOGON`), Linux uses `systemd --user` (documenting `loginctl enable-linger $USER`). Both run inside the user session so OS credential manager (`keyring`) access works without administrator privileges.
- Unseen/low-confidence layouts are quarantined without blocking the run; approving the mapping once in Data Processing resolves the exception and automatically triggers reprocessing. Expired Gmail tokens pause Gmail-dependent recipes and notify once until reconnected.

## 2026-11-29: M8A Export Destinations notes
- Pluggable destination interface (`backend/app/exporters/base.py`) + `DestinationRegistry` feeds the grouped **Export to** dropdown (`Local (no internet)` vs `Cloud (needs approval)`). Adding a new destination requires only one subclass registered in `DestinationRegistry`.
- Built-in destinations: `local_files` (stable CSV + XLSX BI drop folder), `local_sqlite` (portable SQLite `journal_mode=DELETE` with tables + analytical views), `looker_studio` (via Google Sheets or BigQuery + verified Looker Studio Linking API URL), `google_sheets`, and `bigquery` (via `google-api-python-client` REST v2 — zero new packages added; `pyarrow` and DuckDB remain deferred).
- Separate Google Export OAuth authorization (`com.intek.intekpi.exports.google` in OS keyring) isolated from Gmail, enforcing `check_egress` (blocked whenever Offline mode is ON).
- Every cloud publish requires explicit approval after viewing the exact preview (with field exclusion & pseudonymization/anonymization options). Scheduled cloud exports park in `export_approvals` (`awaiting_approval`, keeping only the newest per profile, with configurable expiration). All exports, approvals, rejections, unpublishes, and disconnects are recorded in `export_audit_log` without storing row data.

## 2026-11-30: M8B Offline Mode & Privacy Hardening notes
- Audited all frontend, Rust/Tauri, and Python dependencies and configs (`docs/privacy-and-offline.md`); verified zero telemetry, zero updater plugin, zero CDN assets, strict Tauri CSP + `--proxy-server=http://127.0.0.1:9`, and minimal capabilities (`core:default`, `dialog:allow-open`). Added automated build-failing remote-URL scan (`backend/tests/test_privacy_hardening.py`).
- Added Storage & Data Retention controls (`backend/app/api/privacy.py`, `SettingsPage.tsx`): storage inventory, per-file processed dataset delete, bulk delete for processed data / reports / logs, and confirmed **Delete everything** (DB wipe + `VACUUM` + derived files + logs + OS keyring tokens, never touching original source files).
- Added **No-retention mode** (`no_retention_mode`, plus optional `record_file_hashes` and `record_job_history` toggles) processing files in memory and leaving only generated reports on disk.
- Restricted `<app_data>` directory permissions to the current OS user on startup (`backend/app/security/permissions.py`: `chmod 0700` on POSIX, `icacls` user-only ACL on Windows).
- Evaluated optional **SQLCipher** database encryption in `docs/privacy-and-offline.md` — **deferred pending owner approval** due to native C/OpenSSL build & PyInstaller packaging complexity vs. OS full-disk encryption + user-only ACLs + No-retention mode.

## 2026-12-04: M9 Production Packaging notes
- Packaged Python backend (`intek-pi-backend`) and background worker (`intek-pi-worker`) as PyInstaller one-file sidecars via `scripts/build-sidecar.py` and Tauri `externalBin` (bundling `resources/templates/plotly-cartesian.min.js`).
- Windows installer uses per-user NSIS (`installMode: currentUser`) with `src-tauri/nsis/hooks.nsh` cleanly stopping sidecars and removing `HKCU\...\Run\INTEK-PI-BackgroundWorker` on uninstall; Linux DEB uses `src-tauri/linux/postrm.sh` to remove `intek-pi-worker.service` and declares `recommends: ["tesseract-ocr"]`.
- Added `.github/workflows/release.yml` (Windows + Ubuntu matrix, conditional Authenticode signing via GitHub Actions secrets, SHA-256 checksums + optional GPG signing, never committing keys/certs).
- Added supportability (`GET /api/v1/privacy/diagnostics` with PII/token/path redaction, React `ErrorBoundary`, version display), CycloneDX SBOM (`docs/sbom.json`, 560 components), `docs/threat-model.md`, user/install/upgrade guides, and legal placeholders (`docs/legal-*-placeholder.md`, flagged for legal counsel review).

