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
