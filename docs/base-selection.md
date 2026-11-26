# Base Selection (M0)

Date: 2026-11-26 · Status: **Proposal, awaiting owner decision** · Scope: research only, no code written, nothing forked or installed.

## 0. Method and honesty notes

- Metadata (license, stars, last push, archived flag) comes from the **GitHub REST API on 2026-11-26** (`api.github.com/repos/...` and `/search/repositories`). "Last commit" below is the API `pushed_at` timestamp (last push to any branch), which is a close proxy, not a per-branch commit date.
- The unauthenticated API quota (60 requests/hour) ran out part-way through. Metadata for some secondary candidates (e.g. Redash, pypdfium2, zustand/zod/vite/tailwind/react-router/lucide/uv/uvicorn) was **not fetched**; those are marked "not checked" and must be verified by a license scanner at M1.
- READMEs and official docs were read directly (URLs in section 6). Source code of candidates was **not** reviewed line by line, so "fit" is judged from README/architecture, not from code quality.
- Web-search summaries were only used to *find* candidates. Where a search summary disagreed with the primary source, the primary source won. Example: a summary invented Linking API parameter names that the real Google doc does not use (see `export-destinations-plan.md`).
- The brief said to use the browser. This session had no browser tool, so pages were fetched over HTTP and read as text.
- `git` is not installed on this machine (`git : The term 'git' is not recognized`). No checkpoint commits were possible. This needs fixing before M1.

## 1. Group A: Desktop app templates (Tauri 2 + React + Python)

| Project | License | Stars | Last push | Stack | Win / Linux | Verdict |
|---|---|---|---|---|---|---|
| [fudanglp/tauri-fastapi-full-stack-template](https://github.com/fudanglp/tauri-fastapi-full-stack-template) | MIT | 30 | 2026-02-08 (~9.5 months ago) | Tauri 2; React+TS+Vite, TanStack Router + Query, Tailwind, shadcn/ui; FastAPI, SQLModel, Alembic, SQLite; PyInstaller sidecar | README lists Linux, macOS, Windows | **Closest match. Use as reference, not as a fork** (see below) |
| [dieharders/example-tauri-v2-python-server-sidecar](https://github.com/dieharders/example-tauri-v2-python-server-sidecar) | Apache-2.0 | 125 | 2025-08-02 (~16 months ago) | Tauri 2, **Next.js** frontend, FastAPI, PyInstaller, GitHub Actions deploy | Windows/macOS/Linux per README | Stale (>12 months) and wrong frontend. **Disqualified as a base.** Reference for the sidecar plus CI pattern only |
| [AlanSynn/vue-tauri-fastapi-sidecar-template](https://github.com/AlanSynn/vue-tauri-fastapi-sidecar-template) | Apache-2.0 | 16 | 2025-10-22 | Tauri 2, **Vue**, FastAPI | not checked | Wrong frontend, tiny. **Disqualified** |
| [guilhermeprokisch/tauri-fastapi-react-app](https://github.com/guilhermeprokisch/tauri-fastapi-react-app) | **None declared** | 53 | 2025-03-28 | Tauri, React, FastAPI, Poetry | not checked | No license means all rights reserved. **Disqualified** |
| [tauri-apps/create-tauri-app](https://github.com/tauri-apps/create-tauri-app) | Apache-2.0 (API; project is Apache-2.0/MIT) | 1,656 | 2026-11-26 (today) | Official scaffolder; React-TS template; Rust | Windows/Linux/macOS | **Recommended starting point** |
| [tauri-apps/tauri](https://github.com/tauri-apps/tauri) | Apache-2.0 (API) | 113,190 | 2026-11-26 | Rust core | Windows/Linux/macOS | The shell we already chose; healthy |

Other GitHub searches ("tauri python sidecar react fastapi", "tauri v2 fastapi sidecar", "tauri kpi dashboard", "tauri business intelligence desktop", "tauri local-first dashboard duckdb") returned only hobby repos with 0–4 stars, or one AGPL repo (`Nikki-SU/PaperAssistant`). Nothing else is worth shortlisting.

### Closer look: fudanglp template (the only credible fork candidate)

Verified from its README (`raw.githubusercontent.com/fudanglp/tauri-fastapi-full-stack-template/master/README.md`):

- Three-process design: React WebView ↔ Rust (IPC), WebView → FastAPI over HTTP on fixed ports (1420/1430), FastAPI → Rust over a **Unix socket**. SQLite in the OS app-data directory. PyInstaller bundles the backend; in dev the backend runs in a separate terminal and Tauri does not spawn it.
- Derived from `fastapi/full-stack-fastapi-template` (MIT), forked from a pinned commit, so it carries that project's auth, user models and Alembic setup. Auth is "optional, off by default".

Where it conflicts with `GEMINI.md`:

| Template choice | Our rule | Impact |
|---|---|---|
| TanStack Router | React Router | Swap, touches every route |
| SQLModel | SQLAlchemy + Pydantic | SQLModel is a wrapper over both, but it is not on our approved list. Needs approval or removal |
| bun | npm | Switch tooling and lockfile |
| Fixed ports, no auth | Per-launch random port and token, 127.0.0.1 only | Core security rewrite |
| Unix-socket callback to Rust | Keep Rust thin; must work on Windows | Remove or replace; Windows support is untested by us |
| Backend not spawned in dev | "Dev: managed Python process" | Rewrite sidecar management |
| Generated user/auth CRUD | Not needed | Delete |

Net: after those changes very little of the template would survive except the Makefile glue and the PyInstaller/Tauri wiring. The cost of carrying a single-maintainer, 30-star project's history is not justified.

## 2. Group B: Existing open-source apps covering part of the workflow

**Finding: no existing open-source application covers this product's workflow, and none is a sensible fork.** The relevant pieces are libraries or server products, not desktop apps.

### B1. Gmail attachment downloading

| Project | License | Stars | Last push | Notes |
|---|---|---|---|---|
| [TeWu/GmailAttachmentsExtractor](https://github.com/TeWu/GmailAttachmentsExtractor) | Apache-2.0 | 68 | 2021-05-27 | **Dead (>5 years). Disqualified** |
| [mjseeley/Gmail-Attachment-Downloader](https://github.com/mjseeley/Gmail-Attachment-Downloader) | **None declared** | 53 | 2026-02-20 | No license, unusable |
| [munir131/attachment-downloader](https://github.com/munir131/attachment-downloader) | MIT | 41 | 2026-02-19 | Small script. Reading reference only |
| [TsvetanG2/Email-Attachment-Downloader](https://github.com/TsvetanG2/Email-Attachment-Downloader) | MIT | 5 | 2026-11-09 | Tiny. Not worth adopting |

These are thin wrappers over the Gmail API. The code we need (search, list message parts, download attachments, dedupe by message ID, history) is a few hundred lines on `google-api-python-client`. Writing it ourselves is cheaper than adopting and auditing any of these. Code of these projects was not reviewed.

### B2. Document-to-table extraction (these are libraries, so also listed in Group C)

| Project | License | Stars | Last push | Notes |
|---|---|---|---|---|
| [docling-project/docling](https://github.com/docling-project/docling) | MIT | 71,089 | 2026-11-26 | Strong table extraction. Heavy ML dependencies (model downloads, large install). A packaging and installer-size risk for a PyInstaller sidecar. Revisit if M2 PDFs prove hard |
| [Unstructured-IO/unstructured](https://github.com/Unstructured-IO/unstructured) | Apache-2.0 | 15,793 | 2026-11-24 | Heavy, oriented to LLM pipelines and a hosted service. Poor fit for local-first |
| [microsoft/markitdown](https://github.com/microsoft/markitdown) | MIT | 198,535 (as returned by API) | 2026-11-07 | Converts documents to Markdown, not tables. Wrong output shape |
| [camelot-dev/camelot](https://github.com/camelot-dev/camelot) | MIT | 3,862 | 2026-11-21 | PDF tables; some modes depend on external tools (Ghostscript is AGPL/commercial; verify before use) |

### B3. Desktop BI / dashboarding and KPI reporting

| Project | License | Stars | Last push | Why it is not a base |
|---|---|---|---|---|
| [apache/superset](https://github.com/apache/superset) | Apache-2.0 | 75,693 | 2026-11-26 | Multi-service web server (metadata DB, caching, workers). Not a desktop app; far too heavy to ship |
| [metabase/metabase](https://github.com/metabase/metabase) | **AGPL** core + commercial (API says `NOASSERTION`; [license page](https://www.metabase.com/license/) confirms AGPL and commercial options) | 50,563 | 2026-11-26 | **AGPL: flagged.** JVM server. Not embeddable in a proprietary product without a commercial agreement |
| [grafana/grafana](https://github.com/grafana/grafana) | **AGPL-3.0** ([licensing page](https://grafana.com/licensing/)) | 78,195 | 2026-11-26 | **AGPL: flagged.** Time-series/observability, wrong domain |
| [evidence-dev/evidence](https://github.com/evidence-dev/evidence) | MIT | 7,147 | 2026-11-25 | BI-as-code (Markdown + SQL, Node build). Interesting for static dashboards, but a different build/runtime model. Not a desktop app |

Searches for "kpi dashboard desktop offline", "tauri kpi dashboard", "employee kpi report python excel" found no maintained, permissively licensed project that does HR/KPI consolidation. Redash was not checked (quota). I know of no desktop product in this niche.

## 3. Group C: Libraries that could replace whole modules

All data from the GitHub API on 2026-11-26 unless marked.

| Need | Library | License | Stars | Last push | Notes |
|---|---|---|---|---|---|
| PDF text/tables | [jsvine/pdfplumber](https://github.com/jsvine/pdfplumber) | MIT | 10,933 | 2026-11-21 | **Recommended** (pure Python over pdfminer.six) |
| PDF (fast, render, OCR input) | [pymupdf/PyMuPDF](https://github.com/pymupdf/PyMuPDF) | **AGPL-3.0**, or commercial from Artifex ([docs](https://pymupdf.readthedocs.io/en/latest/about.html)) | 11,202 | 2026-11-26 | **FLAG: `GEMINI.md` lists PyMuPDF, but it is AGPL.** Shipping it in a closed commercial app needs a paid Artifex license. Do not adopt without approval |
| PDF rendering alternative | pypdfium2 (PDFium wrapper) | Apache-2.0 / BSD-3 per its project page | not checked | not checked | Candidate permissive replacement for page rendering before OCR. **Verify license and Windows/Linux wheels in M2** |
| DOCX | [python-openxml/python-docx](https://github.com/python-openxml/python-docx) | MIT | 5,780 | 2026-08-01 | Fine, slower release cadence |
| XLSX read (fast) | [dimastbk/python-calamine](https://github.com/dimastbk/python-calamine) over [tafia/calamine](https://github.com/tafia/calamine) | MIT | 517 / 2,477 | 2026-11-26 / 2026-11-14 | Active; wheels for Win/Linux |
| XLSX read/write | openpyxl | MIT (known; repo is on Heptapod, not GitHub, **not checked**) | n/a | n/a | Needed for formatted workbooks |
| XLSX write (reports) | [jmcnamara/XlsxWriter](https://github.com/jmcnamara/XlsxWriter) | BSD-2-Clause | 3,999 | 2026-11-25 | **Recommended for M4 reports** (charts, formatting, fast). Not on the GEMINI.md list; needs approval. openpyxl can do the job at lower fidelity |
| OCR engine | [tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) | Apache-2.0 | 77,668 | 2026-11-26 | Already chosen. Windows binary bundling still to be decided (open decision) |
| OCR wrapper | [madmaze/pytesseract](https://github.com/madmaze/pytesseract) | Apache-2.0 | 6,396 | 2026-11-02 | Thin subprocess wrapper |
| OCR alternative | [RapidAI/RapidOCR](https://github.com/RapidAI/RapidOCR) | Apache-2.0 | 8,635 | 2026-11-26 | ONNX runtime, no system binary. Worth a spike if Tesseract bundling is painful. Check model licenses |
| OCR (heavy) | PaddleOCR (Apache-2.0, 93k★, 2026-09-16), EasyOCR (Apache-2.0, 30k★, 2026-11-13) | Apache-2.0 | | | Need big ML runtimes (Paddle/PyTorch); poor installer-size fit |
| Gmail client | [googleapis/google-api-python-client](https://github.com/googleapis/google-api-python-client) | Apache-2.0 | 8,980 | 2026-11-24 | **Recommended**; official |
| Google OAuth for desktop | [googleapis/google-auth-library-python-oauthlib](https://github.com/googleapis/google-auth-library-python-oauthlib) | Apache-2.0 | 216 | 2026-02-24 | **Archived on GitHub.** Likely moved into the `google-cloud-python` monorepo; **not verified.** Check PyPI release history and where it is maintained before M6B. Fallback: implement the loopback+PKCE flow with `google-auth` + `requests-oauthlib` or hand-roll (Google documents the flow) |
| BigQuery client | [googleapis/python-bigquery](https://github.com/googleapis/python-bigquery) | Apache-2.0 | 796 | 2026-03-06 | **Archived on GitHub**, same caveat. Verify before M8A |
| Data frames | pandas (BSD-3, 50,645★, 2026-11-25) | BSD-3 | | | On stack |
| Faster frames (deferred) | polars (MIT, 40,519★), duckdb (MIT, 43,370★) | MIT | | | Deferred per rules |
| Columnar files | [apache/arrow](https://github.com/apache/arrow) (pyarrow) | Apache-2.0 | 17,350 | 2026-11-26 | Only if Parquet export is approved |
| Folder watching | [gorakhargosh/watchdog](https://github.com/gorakhargosh/watchdog) | Apache-2.0 | 7,462 | 2026-11-21 | On stack |
| Scheduling | [agronholm/apscheduler](https://github.com/agronholm/apscheduler) | MIT | 7,724 | 2026-11-21 | Rule says 3.x; the repo's main branch is the 4.x rewrite, so confirm 3.x maintenance status at M7 |
| Credential store | jaraco/keyring | MIT per PyPI (API returned no license field), 1,522★, 2026-10-29 | | | Verify license text at M1 |
| API stack | FastAPI (MIT, 105k★), pydantic (MIT), SQLAlchemy (MIT), sqlmodel (MIT) | MIT | | | Active |
| Logging | [Delgan/loguru](https://github.com/Delgan/loguru) | MIT | 24,170 | 2026-11-25 | Optional; stdlib `logging` suffices |
| Sidecar packaging | [pyinstaller/pyinstaller](https://github.com/pyinstaller/pyinstaller) | **GPL-2.0 with a bundling exception** (API: `NOASSERTION`) | 13,166 | 2026-11-22 | OK for commercial use: [PyInstaller license page](https://pyinstaller.org/en/stable/license.html) says output bundles may carry any license and no attribution is required. Do not modify and redistribute PyInstaller itself |
| Charts | [plotly/plotly.js](https://github.com/plotly/plotly.js) | MIT | 18,391 | 2026-11-25 | On stack |
| UI kit | [shadcn-ui/ui](https://github.com/shadcn-ui/ui) (MIT, 129k★), [TanStack/query](https://github.com/TanStack/query) (MIT, 50k★) | MIT | | | On stack |

## 4. Options compared

### Option 1: Minimal scaffold plus libraries (default)
Start from `create-tauri-app` (React-TS), add our own FastAPI sidecar, and use the libraries above.
- **Inherit:** nothing beyond Tauri's own template. No tech debt, no foreign architecture.
- **Licenses:** all permissive (Apache-2.0/MIT) once PyMuPDF is replaced.
- **Fit:** Windows + Linux (Tauri supports both), fully local, commercial-friendly, matches `GEMINI.md` exactly (React Router, SQLAlchemy, npm, random token, 127.0.0.1).
- **Cost:** we write the sidecar lifecycle, token handshake, and PyInstaller wiring ourselves. That is the riskiest plumbing, and the sidecar-on-both-OSes risk should be proven early.
- **Upgrade burden:** only Tauri and library upgrades.

### Option 2: Fork a specific existing app
Only plausible candidate: `fudanglp/tauri-fastapi-full-stack-template` (MIT). No application-level project (Gmail, extraction, BI, KPI) is a viable fork (section 2).
- **Inherit:** a three-process layout whose communication model (fixed ports, Unix socket, no auth) conflicts with our security rules; TanStack Router, SQLModel, bun, an auth/user model we do not want; a single-maintainer project last pushed ~9.5 months ago.
- **License obligations:** MIT, plus the MIT of its upstream FastAPI template: keep notices. Light.
- **Upgrade burden:** we diverge immediately, so upstream merges would be impractical. We would own it all anyway.
- **Fit:** Windows + Linux claimed but unverified by us; local yes; commercial yes (MIT). The fit problem is architecture, not license.

### Option 3: Hybrid
Option 1, plus reading the fudanglp and dieharders sidecar/CI code and copying small, clearly attributed pieces (for example Tauri sidecar spawn/kill and the GitHub Actions matrix) where they save time.
- Same license result as Option 1 (MIT/Apache snippets with attribution recorded in `licenses.md`), none of Option 2's inherited structure.

### Recommendation: Option 3, leaning on Option 1
Start from the official `create-tauri-app` React-TS scaffold and add libraries. Treat the two sidecar templates as **reading references** and copy only small attributed fragments. Reasoning:
1. No existing app does the job. Forcing one would add debt without removing work.
2. The one realistic template conflicts with seven of our rules, so forking removes less work than it appears to.
3. The real risk is the Tauri + PyInstaller sidecar on Windows and Linux. A scaffold keeps the M1 spike small and honest.
4. Everything remains permissive, with one exception to fix: **replace PyMuPDF** (AGPL).

## 5. Flags requiring owner decisions
1. **PyMuPDF is AGPL-3.0.** Options: (a) drop it and use pdfplumber (+ pypdfium2 for rendering, to be verified), (b) buy an Artifex commercial license, (c) keep it and open-source the product. Recommendation: (a).
2. **PyInstaller is GPL-2.0 with a commercial-use exception.** Acceptable as a build tool. Your call whether to treat any GPL-family license as a blocker.
3. **Archived Google libs.** `google-auth-library-python-oauthlib` and `python-bigquery` repos are archived on GitHub. Probably relocated, not abandoned, but unverified.
4. **Packages not on the GEMINI.md list that we might want:** XlsxWriter (BSD-2) for M4, pypdfium2 for M2, pyarrow for Parquet (already "if approved"), RapidOCR as an OCR fallback. None added; approval required.
5. **WebKitGTK (LGPL) and WebView2** are system runtimes Tauri uses on Linux and Windows. They are not on our list; AppImage bundling of WebKitGTK has LGPL obligations (see `licenses.md`).

## 6. Sources
- GitHub REST API, queried 2026-11-26: https://api.github.com/repos/{owner}/{repo}, https://api.github.com/search/repositories
- https://github.com/fudanglp/tauri-fastapi-full-stack-template (README fetched from `raw.githubusercontent.com/.../master/README.md`)
- https://github.com/dieharders/example-tauri-v2-python-server-sidecar
- https://github.com/guilhermeprokisch/tauri-fastapi-react-app
- https://github.com/tauri-apps/create-tauri-app · https://v2.tauri.app/develop/sidecar/ (`bundle.externalBin`)
- https://pyinstaller.org/en/stable/license.html
- https://pymupdf.readthedocs.io/en/latest/about.html
- https://www.metabase.com/license/ · https://grafana.com/licensing/
