# INTEK-PI

Local-first desktop app for employee KPI reporting (Windows 10/11 and Linux). Your data is
read, processed and stored on your own PC. See [`GEMINI.md`](GEMINI.md) for product rules and
[`docs/`](docs/) for plans and decisions.

**Status: Milestone 9 (production packaging & release readiness).** Full M1–M9 implementation:
Tauri 2 desktop shell, local ingestion (CSV/XLSX/XLS/DOCX/PDF/SQLite/SQL/JSON/TXT + OCR), KPI engine,
8-sheet Excel/CSV/PDF/standalone HTML reports (saved to `Desktop\INTEK-PI Reports` or user-chosen folder),
offline Plotly dashboards, watched folders, read-only Gmail import, always-on background automation,
pluggable export destinations (Looker Studio, Google Sheets, BigQuery, local BI files & SQLite),
Offline mode & no-retention privacy hardening, PyInstaller sidecars (`intek-pi-backend` + `intek-pi-worker`),
Windows/Linux installers, GitHub Actions release/signing CI, CycloneDX SBOM, threat model, and user/install guides.

## Architecture

```
Tauri 2 shell (Rust, thin)  ──spawns──►  Python backend (FastAPI, 127.0.0.1, random port)
       │  IPC: address + per-launch token            ▲
       ▼                                              │ HTTP + "Authorization: Bearer <token>"
React UI (webview, strict CSP) ───────────────────────┘
```

- The shell generates a random token on every launch, starts the backend, and gives the
  address and token to the UI over Tauri IPC. Every API route rejects requests without the token.
- The backend binds `127.0.0.1` on a free port it chooses itself. It exits when the shell closes
  its stdin, so closing or crashing the app never leaves an orphan process.
- The UI never talks to the internet (CSP `connect-src` allows only IPC and `127.0.0.1`).
- Internet access, later, happens only in the backend, only to the Google hosts listed in
  `backend/app/core/network.py`, and never while **Offline mode** is on.

## Prerequisites

| Tool | Version used | Notes |
|---|---|---|
| Node.js + npm | 22+ (tested on 26) | |
| Rust + Cargo | stable (tested 1.100) | https://rustup.rs |
| Python | 3.12 | installed automatically by uv |
| uv | 0.13+ | https://docs.astral.sh/uv/ |
| Git | any recent | |
| **Windows** | Windows 10/11 | Microsoft C++ Build Tools ("Desktop development with C++") and WebView2 (ships with Windows 11 and recent Windows 10) |
| **Linux** | | `libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev` (Debian/Ubuntu names) |

## Setup

```bash
# 1. Backend (creates backend/.venv with Python 3.12 and installs locked dependencies)
cd backend && uv sync && cd ..

# 2. Frontend and shell dependencies
npm --prefix frontend ci
npm ci
```

## Run

```bash
npm run dev        # from the repository root: starts Vite, compiles Rust, opens the app
```

The first run compiles the Rust dependencies (a few minutes). The app starts the backend
itself; you never start a server by hand.

Data and logs live in the OS app-data folder for `com.intek.intekpi`:

- Windows: `%APPDATA%\com.intek.intekpi\` (database `intek_pi.db`, logs in `logs\`)
- Linux: `~/.local/share/com.intek.intekpi/`

Logs: `logs/backend.log` (rotating, redacted) and `logs/shell.log` (rotating). They never contain
tokens, request bodies, query strings or personal data.

## Test

```bash
cd backend && uv run pytest -q          # backend: auth, settings, DB/migrations, egress policy, logging
cd frontend && npm test                 # frontend: sidebar, startup/error states, authenticated calls
cd frontend && npm run typecheck && npm run build
```

> On Windows the backend tests open loopback sockets (the async event loop uses one). If you run
> them in a sandbox that blocks loopback networking they will hang; run them in a normal shell.

CI (`.github/workflows/ci.yml`) runs all of the above plus a debug Tauri build on
`windows-latest` and `ubuntu-latest`.

## Strict network test (Windows, needs an Administrator PowerShell)

Proves the app needs no internet. It blocks all outbound traffic for the app's programs with
Windows Firewall rules, launches the built app, records every connection attempt, checks the app
still works, then removes the rules (even on Ctrl+C or failure). Loopback is never filtered, so the
frontend-to-backend channel keeps working.

`powershell
# one-time: build the debug app (embeds the UI; no dev server needed)
npx tauri build --debug --no-bundle

# then, in an ADMINISTRATOR PowerShell from the repository root:
powershell -ExecutionPolicy Bypass -File scripts\strict-network-test.ps1                 # our programs only
powershell -ExecutionPolicy Bypass -File scripts\strict-network-test.ps1 -BlockWebView2  # also the Edge WebView2 runtime
`

-BlockWebView2 also cuts internet for every other WebView2 app on the PC (Teams, Outlook, vendor
tools) for about two minutes. Without it, the Microsoft runtime's own connections (see
docs/decisions.md) will be reported as expected. A pass means no connection reached
**Established** state to a non-loopback address and the app still started and showed a healthy backend.
If a run is interrupted, remove leftovers with:
Get-NetFirewallRule -DisplayName 'KPI-StrictNetTest*' | Remove-NetFirewallRule.

## Troubleshooting

| Symptom | Fix |
|---|---|
| UI says "The local backend is not running: Backend Python not found" | Run `uv sync` in `backend/`. |
| `npm run dev` fails with "port 1420 is in use" | Close the other Vite/Tauri instance (the port is fixed by Tauri). |
| Backend exits immediately | Open `logs/backend.log`. A config error also prints `CONFIG ERROR` and exits code 2. |
| Command not found for `cargo` or `node` right after installing | Open a new terminal so `PATH` refreshes. |
| Blank window on Linux | Install the webkit2gtk packages above. |
| Backend tests hang | See the loopback note under Test. |

## Not in M1

Packaged installers and the PyInstaller backend sidecar (M9), Gmail (M6B), importers (M2),
KPI engine (M3), reports (M4), dashboards (M5), automation (M7), exports (M8A), offline-mode proof (M8B).
In release builds the shell reports "backend sidecar not built yet" instead of starting anything.
