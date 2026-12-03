# Dependency and License Register

Date opened: 2026-11-26 (M0) · Owner: project maintainers · Rule: shipped code must be MIT, Apache-2.0 or BSD (or similarly permissive: ISC, PSF, public domain). GPL, AGPL, SSPL and source-available licenses are flagged and need owner approval.

**Verification column:** `API` = license read from the GitHub API on 2026-11-26 · `Doc` = read on the project's official page, fetched 2026-11-26 · `Know` = from general knowledge, **not yet verified**. Every `Know` row must be confirmed by a license scanner at M1 (`pip-licenses`, `license-checker`, `cargo-deny` or equivalent) once lockfiles exist. **Versions are not pinned yet:** they are recorded when lockfiles are created in M1.

## Status key
✅ permissive, approved on the stack · ⚠️ needs a decision or action · ⛔ conflicts with the license rule · ⏳ deferred, not adopted yet · 🅿️ proposed addition, **not approved**

## 1. Flagged items (read first)

| # | Item | License | Problem | Proposed action |
|---|---|---|---|---|
| F1 | **PyMuPDF** (listed in `GEMINI.md` for M2) | **AGPL-3.0**, or commercial from Artifex (API, Doc) | ⛔ Copyleft network license, incompatible with a closed commercial product unless a commercial license is bought | Do not adopt. Use pdfplumber (MIT) and, if page rendering is needed for OCR, pypdfium2 (verify), or buy an Artifex license. **Owner decision** |
| F2 | **PyInstaller** (M9 packaging) | GPL-2.0 **with exception** permitting commercial bundles; some files Apache-2.0 (Doc) | ⚠️ GPL-family, but bundled output can carry any license and needs no attribution | Accept as a build-time tool only; never modify and redistribute it. Owner to confirm acceptance |
| F3 | **WebKitGTK** (Tauri's Linux webview) | LGPL-2.1+ / related (Know) | ⚠️ A system library on DEB installs. If an **AppImage** bundles it, LGPL notice and relinking obligations apply | Resolve in M9; keep it dynamically linked and ship notices |
| F4 | **WebView2 runtime** (Tauri on Windows) | Microsoft proprietary redistributable (Know) | ⚠️ Not open source; permitted for redistribution under Microsoft terms | Confirm bootstrapper terms in M9 |
| F5 | **Archived upstream repos:** `google-auth-library-python-oauthlib`, `python-bigquery` | Apache-2.0 (API) | ⚠️ GitHub repos archived (2026-02-24 and 2026-03-06); probably relocated, **not verified** | Check PyPI and the new home before M6B and M8A; plan a fallback |
| F6 | **Metabase** and **Grafana** (BI tools surveyed, not dependencies) | AGPL (Doc) | ⛔ if bundled or modified | Never bundle; handoff by file only |
| F7 | **Tableau Hyper API** (if built later) | Proprietary Salesforce terms (Doc: "© Salesforce") | ⚠️ Not open source; redistribution terms unchecked | Review terms before any bundling |
| F8 | **Tesseract language data** and **Windows Tesseract binary** | Tesseract: Apache-2.0 (API); trained data and third-party Windows builds have their own notices (Know) | ⚠️ Bundling strategy still open | Decide at M2; record exact source and hash of every shipped binary |
| F9 | `keyring` | API returned no license field; PyPI says MIT (Know) | ⚠️ Confirm the license text | Verify at M1 |
| F10 | Ghostscript (if Camelot is ever used) | AGPL / commercial (Know) | ⛔ if shipped | Camelot not adopted |

## 2. Application stack from `GEMINI.md`

### Desktop shell
| Component | Role | License | Verified | Status |
|---|---|---|---|---|
| Tauri 2 (`tauri-apps/tauri`) | Desktop shell | Apache-2.0 (project is Apache-2.0 or MIT) | API | ✅ |
| `tauri-plugin-shell` | Spawn/manage the sidecar | Apache-2.0 | API | ✅ |
| Rust toolchain and crates | Tauri's dependency tree | MIT / Apache-2.0 mostly | Know | ⚠️ run `cargo-deny` at M1 |
| `create-tauri-app` | Project scaffold (build-time) | Apache-2.0 | API | ✅ |

### Frontend (npm)
| Component | Role | License | Verified | Status |
|---|---|---|---|---|
| React | UI | MIT | Know | ✅ |
| TypeScript | Language | Apache-2.0 | Know | ✅ |
| Vite | Build | MIT | Know | ✅ |
| Tailwind CSS | Styling | MIT | Know | ✅ |
| shadcn/ui | Component source (copied into repo) | MIT | API | ✅ |
| Radix UI (via shadcn) | Primitives | MIT | Know | ✅ |
| Lucide | Icons | ISC | Know | ✅ |
| Zustand | State | MIT | Know | ✅ |
| React Router | Routing | MIT | Know | ✅ |
| TanStack Query | Data fetching | MIT | API | ✅ |
| Zod | Validation | MIT | Know | ✅ |
| Plotly.js (minimal dist bundle) | Charts | MIT | API | ✅ |
| Fonts | Must be bundled (no CDN) | e.g. Inter: SIL OFL 1.1 (Know) | Know | ⚠️ pick fonts and record license |

### Backend (Python 3.12, uv)
| Component | Role | License | Verified | Status |
|---|---|---|---|---|
| Python 3.12 | Runtime | PSF License | Know | ✅ |
| FastAPI | API | MIT | API | ✅ |
| Uvicorn | ASGI server | BSD-3-Clause | Know | ✅ |
| Pydantic | Models | MIT | API | ✅ |
| SQLAlchemy | ORM | MIT | API | ✅ |
| SQLite (stdlib `sqlite3`) | Database | Public domain | Know | ✅ |
| Pandas | Data | BSD-3-Clause | API | ✅ |
| NumPy | Data | BSD-3-Clause | Know | ✅ |
| uv | Package manager (dev tool) | Apache-2.0 or MIT | Know | ✅ |

### Documents (M2)
| Component | Role | License | Verified | Status |
|---|---|---|---|---|
| ~~PyMuPDF~~ | PDF | **AGPL-3.0** | API, Doc | ⛔ see F1 |
| python-docx | DOCX | MIT | API | ✅ |
| openpyxl | XLSX read/write | MIT | Know | ✅ |
| python-calamine | Fast XLSX/XLS read | MIT | API | ✅ |
| Tesseract OCR (system binary) | OCR | Apache-2.0 | API | ⚠️ F8 |
| pdfplumber | PDF text/tables (replaces PyMuPDF) | MIT | API | 🅿️ proposed |
| pypdfium2 | PDF page rendering | Apache-2.0 / BSD-3 | Know | 🅿️ proposed, verify |
| pytesseract | OCR wrapper | Apache-2.0 | API | 🅿️ proposed |

### Later milestones
| Component | Milestone | License | Verified | Status |
|---|---|---|---|---|
| watchdog | M6A | Apache-2.0 | API | ✅ |
| google-api-python-client | M6B, M8A | Apache-2.0 | API | ✅ |
| google-auth | M6B, M8A | Apache-2.0 | Know | ✅ |
| google-auth-oauthlib | M6B | Apache-2.0 | API (repo archived) | ⚠️ F5 |
| google-cloud-bigquery | M8A | Apache-2.0 | API (repo archived) | ⚠️ F5 |
| keyring | M6B (credential manager) | MIT | Know | ⚠️ F9 |
| APScheduler 3.x | M7 | MIT | API | ✅ (confirm 3.x maintenance) |
| PyInstaller | M9 | GPL-2.0 + exception | Doc | ⚠️ F2 |
| Tauri bundler / GitHub Actions | M9 | Apache-2.0 / n.a. | API | ✅ |

### Deferred (not adopted)
| Component | License | Verified | Status |
|---|---|---|---|
| DuckDB | MIT | API | ⏳ |
| SQLGlot | MIT | API | ⏳ |
| pyarrow (Apache Arrow) | Apache-2.0 | API | ⏳ only if Parquet approved |

### Candidates proposed in M0, not yet approved
| Component | Use | License | Verified |
|---|---|---|---|
| XlsxWriter | Formatted Excel reports (M4) | BSD-2-Clause | API |
| RapidOCR | OCR fallback without a system binary | Apache-2.0 | API (model license unchecked) |
| loguru | Logging (stdlib `logging` suffices) | MIT | API |
| SQLModel | Only if forking the fudanglp template (not recommended) | MIT | API |

## 3. Reference projects consulted (no code copied yet)

| Project | License | Use |
|---|---|---|
| fudanglp/tauri-fastapi-full-stack-template | MIT | Reading reference for sidecar and PyInstaller wiring. If any file is copied, keep its copyright notice and add it here |
| fastapi/full-stack-fastapi-template (upstream of the above) | MIT (Know) | Same |
| dieharders/example-tauri-v2-python-server-sidecar | Apache-2.0 | Reading reference for sidecar and GitHub Actions. If copied, retain license and NOTICE |
| AlanSynn/vue-tauri-fastapi-sidecar-template | Apache-2.0 | Not used |
| guilhermeprokisch/tauri-fastapi-react-app | **none declared** | **Must not be copied** (all rights reserved) |

## 4. Process
1. Every dependency added gets a row here **in the same commit** that adds it: name, version, license, source URL of the license check, and role.
2. At M1, generate machine-readable reports from the lockfiles (`pip-licenses`, `license-checker`, `cargo-deny`) and reconcile every `Know` row.
3. Re-run before each release (M9) and ship a third-party notices file in the installer.
4. Flag GPL/AGPL/SSPL/source-available/no-license and wait for owner approval; the choice and date go in a "Decisions" section here.

## 5. Decisions log
| Date | Decision | By |
|---|---|---|
| _pending_ | F1: PyMuPDF replacement | owner |
| _pending_ | F2: PyInstaller accepted as build tool | owner |

## 6. Added during M1 (test and tooling only; not shipped to users)

| Component | Use | License | Verified | Note |
|---|---|---|---|---|
| pytest | Backend tests | MIT | Know | Not on the GEMINI.md list; test-only, flagged to owner |
| httpx | FastAPI TestClient dependency | BSD-3-Clause | Know | Test-only. Starlette warns it is deprecated in favour of httpx2: revisit |
| vitest, jsdom | Frontend tests | MIT | Know | Test-only, flagged to owner |
| @testing-library/react, jest-dom, user-event | Frontend tests | MIT | Know | Test-only |
| @radix-ui/react-alert-dialog, @radix-ui/react-slot | shadcn-style confirmation dialog and Button | MIT | Know | Part of the shadcn/ui stack |
| class-variance-authority, clsx, tailwind-merge | shadcn-style styling helpers | Apache-2.0 / MIT / MIT | Know | Part of the shadcn/ui stack |
| @tailwindcss/vite | Tailwind v4 Vite plugin | MIT | Know | |
| getrandom (Rust) | OS random source for the per-launch token | MIT or Apache-2.0 | Know | Only direct Rust dependency added beyond Tauri, serde, serde_json |
| opentelemetry-api (Python, transitive) | Pulled in by a FastAPI dependency | Apache-2.0 | Know | Verify it makes no network calls (no exporter configured); check with pip-licenses at M1 close |
| Microsoft Edge WebView2 runtime | Windows webview | Microsoft proprietary | Doc | See flag F4 and the network finding in README |

## 7. Added during M2 (ingestion)

Versions are from `backend/uv.lock`; licenses read from the installed package metadata on 2026-11-29.

| Component | Use | License | Verified | Note |
|---|---|---|---|---|
| openpyxl 3.1.5 | Excel (kept for M4 report writing; M2 reads via calamine) | MIT | Metadata | On the GEMINI.md list |
| python-calamine 0.9.1 | Fast read-only XLSX/XLS parsing | MIT | Metadata | On the GEMINI.md list |
| python-docx 1.2.0 | DOCX text and tables | MIT | Metadata | On the GEMINI.md list; pulls lxml (BSD-3-Clause) |
| pdfplumber 0.11.11 | PDF text and tables | MIT | Metadata | Replaces PyMuPDF (AGPL), owner-approved |
| pdfminer.six | PDF engine behind pdfplumber | MIT | Metadata | Transitive |
| pypdfium2 5.15.2 | Render PDF pages for OCR | BSD-3-Clause / Apache-2.0 (bundles PDFium, BSD-3-Clause) | Metadata | Replaces PyMuPDF; dependency-license text should be shipped in M9 notices |
| pytesseract 0.3.13 | Python wrapper that runs the Tesseract binary | Apache-2.0 | Metadata | On the GEMINI.md list |
| Tesseract OCR (system binary) | OCR engine | Apache-2.0 | Doc | **Not bundled yet.** Must be installed separately; bundling strategy is an open M9 decision |
| pillow 13.0.0 | Image handling for OCR | MIT-CMU (HPND) | Metadata | Permissive |
| tauri-plugin-dialog 2.8.4 / @tauri-apps/plugin-dialog 2.8.4 | Native open-file dialog ("Browse files") in Document Manager | MIT OR Apache-2.0 | Metadata | Official Tauri v2 plugin; capability restricted to `dialog:allow-open` only |
| reportlab 5.1.2 | Runtime PDF summary report generation (M4) + sample generator | BSD | Metadata | Promoted from `samples` group to runtime dependencies in M4; permissive BSD |
| xlwt 1.3.0 | **Sample-file generator only** (`samples` dependency group) | BSD | Metadata | Dev-only, not shipped. Not on the GEMINI.md list: flagged to owner |

## 8. Added during M5 (dashboards)

| Component | Use | License | Verified | Note |
|---|---|---|---|---|
| plotly.js-cartesian-dist-min 4.3.1 | Minimal offline Plotly cartesian bundle (bar, line, heatmap, histogram) for interactive Dashboards & standalone offline HTML export | MIT | Metadata (`package.json`) | On the GEMINI.md list (`Plotly.js minimal dist bundle`); 1.39 MB local bundle, zero CDN/network calls |

## 9. Added during M6A (local folder import)

| Component | Use | License | Verified | Note |
|---|---|---|---|---|
| watchdog 7.1.1 | OS file-system event monitoring for local watched folders | Apache-2.0 | Metadata (`uv.lock` / PyPI) | On the GEMINI.md list (`Folder watching (M6A): watchdog`); zero network activity |

## 10. Added during M6B (Gmail connector)

| Component | Use | License | Verified | Note |
|---|---|---|---|---|
| google-auth 2.63.1 | Google OAuth 2.0 credential handling & token refresh | Apache-2.0 | Metadata (`uv.lock`) | On the GEMINI.md list |
| google-auth-oauthlib 1.5.0 | Desktop loopback + PKCE OAuth 2.0 flow | Apache-2.0 | Metadata (`uv.lock`) | On the GEMINI.md list |
| google-api-python-client 2.202.0 | Official Gmail API v1 client | Apache-2.0 | Metadata (`uv.lock`) | On the GEMINI.md list |
| keyring 25.7.0 | OS credential manager storage (Windows Credential Manager / Linux Secret Service) | MIT | Metadata (`uv.lock`) | Confirmed MIT (resolves F9); stores OAuth client config and refresh tokens |

## 11. Added during M7 (end-to-end automation)

| Component | Use | License | Verified | Note |
|---|---|---|---|---|
| apscheduler 3.11.3 | Separate-process background job scheduler (cron, interval, misfire coalescing) | MIT | Metadata (`uv.lock`) | On the GEMINI.md list (`Scheduling (M7): APScheduler 3.x`) |
| tzlocal 5.4.5 | Transitive APScheduler timezone helper | MIT | Metadata (`uv.lock`) | Permissive |
| tzdata 2026.6 | Transitive IANA timezone database for Windows | Apache-2.0 | Metadata (`uv.lock`) | Permissive |

## 12. Added during M8A, M8B, M9 & v1.1 (Lockfile-Pinned Summary)

- **M8A (Export Destinations):** Zero new dependencies added (reused `google-api-python-client` 2.202.0 for Sheets & BigQuery REST v2, stdlib `sqlite3`, `openpyxl` 3.1.5).
- **M8B (Offline Mode & Privacy Hardening):** Zero new dependencies added (stdlib + OS `chmod`/`icacls`).
- **M9 (Production Packaging):** Added **`pyinstaller 6.22.3`** (`dev` group only, build-time packaging tool, GPL-2.0 with commercial bundling exception — never redistributed). Generated full CycloneDX 1.5 SBOM in `docs/sbom.json` (**560 locked components** across `backend/uv.lock`, `frontend/package-lock.json`, and `src-tauri/Cargo.lock`).
- **v1.1 (Microsoft 365 Graph + Read-Only IMAP + Welcome Setup + Watch New Files Only):** Zero new runtime dependencies added (Microsoft 365 uses stdlib `http.server`/`hashlib`/`secrets` + `requests 2.34.2`; Read-Only IMAP uses stdlib `imaplib` + `email`; tooltips use pure CSS/Tailwind).

### Direct Locked Runtime Versions (Verified from Lockfiles / `docs/sbom.json`)
- **Backend (`uv.lock`):** `fastapi 0.165.0` (MIT), `uvicorn 0.54.0` (BSD-3-Clause), `pydantic 2.14.4` (MIT), `sqlalchemy 2.1.9` (MIT), `openpyxl 3.1.5` (MIT), `python-calamine 0.9.1` (MIT), `python-docx 1.2.0` (MIT), `pdfplumber 0.11.11` (MIT), `pypdfium2 5.15.2` (Apache-2.0/BSD-3-Clause), `pytesseract 0.3.13` (Apache-2.0), `pillow 13.0.0` (MIT-CMU), `reportlab 5.1.2` (BSD), `watchdog 7.1.1` (Apache-2.0), `google-auth 2.63.1` (Apache-2.0), `google-auth-oauthlib 1.5.0` (Apache-2.0), `google-api-python-client 2.202.0` (Apache-2.0), `keyring 25.7.0` (MIT), `apscheduler 3.11.3` (MIT), `requests 2.34.2` (Apache-2.0).
- **Frontend (`frontend/package-lock.json`):** `react`, `react-dom`, `react-router-dom`, `@tanstack/react-query`, `zustand`, `zod`, `lucide-react` (ISC), `plotly.js-cartesian-dist-min 4.3.1` (MIT), `@tauri-apps/api`, `@tauri-apps/plugin-dialog` (MIT/Apache-2.0).
- **Desktop Shell (`src-tauri/Cargo.lock`):** `tauri 2.x`, `tauri-plugin-dialog 2.x`, `serde`, `serde_json`, `getrandom` (MIT/Apache-2.0).
