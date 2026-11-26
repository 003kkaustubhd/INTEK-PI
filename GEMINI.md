# KPI Intelligence: Project Rules

Persistent rules for every session. Read this first. Milestone-specific tasks arrive as separate prompts.

## Product
KPI Intelligence is a local-first, cross-platform (Windows 10/11, Linux) desktop app for employee KPI reporting.
Pipeline: ingest files (manual import, watched folders, or scheduled Gmail attachment download) -> extract -> clean/validate -> map columns to a standard KPI schema -> consolidate -> calculate KPIs -> Excel/CSV reports -> offline interactive dashboards -> optional, user-approved publishing to Looker Studio (via Google Sheets/BigQuery).
Target users: HR teams, managers, analysts. Intended to become a commercial product.
**Local-first by design.** All reading, processing, storage and dashboards happen on the user's PC. Internet traffic is limited to: (1) **Gmail import**, a core required feature, inbound and read-only via the official Gmail API; (2) **Export destinations**, a built-in feature where the user picks a destination from an "Export to" dropdown. Destinations are either **local** (files or a local database for BI tools on the same machine, no internet) or **cloud** (Looker Studio via Google Sheets/BigQuery first; others later), and cloud exports need explicit user approval. Nothing else touches the internet: no telemetry, analytics or auto-update. A master **Offline mode** switch blocks all internet traffic on demand.

## Stack (do not add dependencies outside this list without asking)
- Desktop shell: Tauri 2 (Rust). Keep Rust thin: process management, IPC, OS integration only.
- Frontend: React, TypeScript, Vite, Tailwind CSS, shadcn/ui, Lucide, Zustand, React Router, TanStack Query, Zod, Plotly.js (use the minimal dist bundle).
- Backend: Python 3.12, FastAPI, Uvicorn, Pydantic, SQLAlchemy, SQLite (WAL mode).
- Data: Pandas, NumPy. DuckDB and SQLGlot are deferred: add only when a milestone demonstrably needs them.
- Documents (from M2): PyMuPDF, python-docx, openpyxl, python-calamine, stdlib sqlite3, Tesseract OCR (system binary: must be bundled/documented for installers).
- Folder watching (M6A): watchdog.
- Gmail (M6B): official Gmail API, google-auth, google-auth-oauthlib, google-api-python-client.
- Export destinations (M8A): Google Sheets via google-api-python-client; BigQuery via google-cloud-bigquery; Parquet via pyarrow only if approved; other destinations per `docs/export-destinations-plan.md`.
- Scheduling (M7): APScheduler 3.x inside a separate worker process.
- Packaging (M9): PyInstaller sidecar + Tauri bundler + GitHub Actions.
- Package managers: npm, uv, Cargo. Keep lockfiles committed. Use stable, compatible versions.

## Architecture
Monorepo with three components and strict boundaries:
1. **Desktop frontend** (`frontend/`, `src-tauri/`): UI only. No business logic.
2. **Python backend** (`backend/`): all extraction, KPI logic, reporting, DB access. Managed by Tauri (dev: managed Python process; prod: PyInstaller sidecar via Tauri external binaries).
3. **Background worker** (`backend/app/scheduler/`): separate process that survives window close. Windows: Task Scheduler integration. Linux: systemd user service. Never rely on an in-process scheduler outliving its process.

Frontend <-> backend: authenticated localhost (per-launch random token, bound to 127.0.0.1 only) or local IPC. Never expose an unauthenticated API.
Backend and worker share SQLite in WAL mode; design writes to tolerate concurrent access.

Suggested layout (create progressively, never hundreds of empty files):
```
frontend/src/{components/{common,charts,layout},pages,services,hooks,stores,types}
src-tauri/{src/commands,capabilities,binaries}
backend/app/{api,core,importers,integrations/gmail,exporters/{base,looker_studio,google_sheets,bigquery,files,local_db},processors,analytics,reporting,scheduler,database,security}
backend/tests  resources/{templates,sample_data,icons}  scripts  docs  .github/workflows
```

## UI standards
Modern, minimal enterprise look (Linear/Notion-style). Light and dark modes, sidebar navigation, consistent spacing, loading/empty/error states, toasts, confirmation dialogs for destructive actions.
Sidebar: Overview, Email Manager, Document Manager, Data Processing, KPI Analytics, Reports, Dashboards, Automation, Integrations, Settings. Unbuilt pages show a clear "coming in a later milestone" empty state.
Never hardcode fake production statistics. Dev-preview data must be clearly labelled synthetic.

## Data rules
- Never silently discard records. Rejected/odd rows go to a data-quality report with a reason.
- Handle division by zero and missing values explicitly.
- KPI formulas are configurable. Defaults: Achievement % = Actual / Target * 100; Variance = Actual - Target; Variance % = (Actual - Target) / Target * 100.
- Processing should be idempotent (stable file hashes / message IDs for duplicate detection).
- Only anonymized or synthetic employee data in the repo and tests.

## Security rules
- Never execute code or commands from downloaded/ingested files.
- SQL and SQLite files from untrusted sources: open read-only, parse/inspect only, never run arbitrary statements from them.
- Enforce file size limits, file-type validation by content (not just extension), safe temp-file handling, request validation.
- Tokens in the OS credential manager. Least-privilege OAuth scopes. Audit logs; logs must not contain employee data or secrets.
- Provide data deletion controls.
- **Network discipline.** The frontend never talks to the internet: strict Tauri CSP (connect-src limited to the local backend), no CDN assets/fonts, no analytics, no updater. Internet access happens only in the backend, only to the hosts of Gmail and of the cloud export destinations the user has enabled, and never while Offline mode is ON. Any dependency that phones home must be removed or disabled. Verify, don't assume.
- Gmail and publishing tokens live in the OS credential manager, with separate authorizations and least-privilege scopes. Cloud exports require explicit user approval for every publish, including scheduled runs (which wait in an Awaiting approval queue) with a preview of exactly what is sent; local-only exports never use the internet.
- Keep user files in place by default (reference and hash them; don't copy or move originals). Store only derived data the app needs, in the app-data directory. Provide retention controls and a delete-everything option.
- Never commit credentials, secrets, real employee datasets, or private reports. Keep `.gitignore` current.
- No confidential employee data to external AI services by default.

## Roadmap (one milestone per session; do not start the next unprompted)
- M0 Base selection and access plans (research only, no app code): choose the starting base project, write the Gmail access plan and the export destinations plan.
- M1 Foundation: shell, UI skeleton, managed backend, secure IPC, SQLite, logging, health.
- M2 Local ingestion: parsers for CSV, XLSX/XLS, DOCX, PDF, SQLite/SQL, JSON/TXT; OCR; **anonymized sample files in `resources/sample_data/`**.
- M3 KPI engine: column detection/mapping, cleaning, validation, consolidation, formulas.
- M4 Reporting: Excel workbook (Raw_Data, Cleaned_Data, Employee_Summary, Department_Summary, KPI_Analysis, Monthly_Trends, Dashboard_Data, Data_Quality_Report), CSV, PDF, templates.
- M5 Dashboards: offline Plotly dashboards, filters, drill-downs, heatmaps, distributions.
- M6A Local folder import: watched folders, safe detection of new/changed files, hash dedupe, processing history. Originals never modified or moved.
- M6B Gmail import (core, required): OAuth, search, attachment discovery/download, dedupe, history, using the Gmail API only (no browser automation or scraping).
- M7 End-to-end automation: recipes, orchestrator with resumable idempotent stages, schedule/new-email/folder triggers, exception quarantine, always-on worker (Task Scheduler / systemd user service), notifications, history.
- M8A Export destinations: pluggable "Export to" dropdown. Looker Studio first (via Google Sheets/BigQuery, with live refresh), plus local BI handoff (files, local database) and a destination interface for adding Power BI, Tableau and others. Consent preview, saved export profiles, per-publish approval (scheduled runs wait in an Awaiting approval queue), audit log.
- M8B Offline mode and privacy hardening: prove zero outbound traffic in Offline mode, retention/delete controls, no-retention mode.
- M9 Production: Windows installer, Linux AppImage + DEB, PyInstaller sidecar, CI, code signing, manual update path.

## Automation principle
The goal is a fully automated chain: Gmail search -> attachment download -> extraction -> mapping -> validation -> KPI calculation -> reports (Excel/CSV/PDF/interactive HTML) -> export (e.g. Looker Studio). After one-time setup (a saved *automation recipe*, approved mapping profiles, saved export profiles) it must run unattended on a schedule or on new matching email.
Humans are involved only by exception, plus one-click approval of every cloud publish: unseen file layouts, low-confidence mappings, failed validation, expired Gmail access. Exceptions are quarantined with a clear reason and a notification, and never block the rest of the run. Never guess, never silently drop data. Every stage is idempotent and resumable.
**What the user is ever asked to do:** (1) one-time onboarding: connect Gmail, name the sender email(s) and the file(s) to import (type and optional filename pattern), then confirm the auto-detected layout once; (2) approve each publish to Looker Studio or any other cloud destination; (3) re-authenticate when Google access expires or is revoked. Nothing else: no schedule questions, no per-run prompts, no setup chores. Sensible defaults are created automatically (daily schedule, default report and dashboard, background worker registered at login) and stay editable later.

## Base project and licensing
- The starting point is chosen in M0 (`docs/base-selection.md`). Default: a minimal official/permissive Tauri + React + Python scaffold, reusing libraries rather than forking a large app.
- This is a commercial product: code that ships must be under permissive licenses (MIT, Apache-2.0, BSD). Flag GPL, AGPL, SSPL and "fair-code"/source-available licenses and do not adopt them without my approval.
- Record every third-party dependency and license in `docs/licenses.md`.

## Working style
1. Inspect the workspace and environment before changing anything.
2. Use the terminal; read actual output; never assume a command succeeded.
3. Explain before installing software or changing system settings. Ask approval for destructive or elevated operations.
4. Run the app and tests. Do not claim a feature works without testing it.
5. Commit Git checkpoints at meaningful points. Do not overwrite working code unnecessarily.
6. Keep README and `docs/` current.
7. End each milestone with: files changed, structure, dependencies, run commands, tests run with real results, known limitations, remaining work.

## Open decisions (flag, do not silently decide)
- **Gmail scope and Google verification:** `gmail.readonly` is a restricted scope. Commercial distribution likely needs OAuth app verification and a security assessment. Gmail import is required, so resolve this in M0 (alternatives: user supplies their own OAuth client; narrower scopes).
- Whether to keep Tauri + Python sidecar or simplify (revisit after M1 if sidecar packaging proves painful).
- Google OAuth apps in testing mode have short-lived refresh tokens (verify current rules), which breaks unattended Gmail; plan for a published/verified app or equivalent in M0.
- Tesseract bundling strategy per OS.
- Optional encryption of the local database (SQLCipher) at M8B.
