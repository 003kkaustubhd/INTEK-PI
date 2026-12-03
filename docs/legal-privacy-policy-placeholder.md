# Privacy Policy — DRAFT PLACEHOLDER

> **⚠️ LEGAL REVIEW REQUIRED:** This document is a **placeholder template** created during engineering milestone M9. It is **not** legal advice and **must be reviewed and finalized by qualified legal counsel** (including GDPR/CCPA/Google API Limited Use compliance) before commercial distribution of INTEK-PI.

## 1. Local-First Privacy Architecture
INTEK-PI is designed so that your employee KPI data stays on your own computer:
- **Zero telemetry or analytics:** INTEK-PI does not collect usage analytics, crash telemetry, or advertising identifiers.
- **Zero background auto-updates:** Updates are strictly manual.
- **Offline mode:** Turning on Offline mode blocks all outbound network traffic from the application.

## 2. Data Stored Locally on Your Device
- Derived KPI tables, mapping profiles, automation recipes, and history in `<app_data>/intek_pi.db` (protected by user-only OS folder permissions).
- Generated reports in `Desktop\INTEK-PI Reports` (or your chosen folder).
- OAuth tokens (if you connect Gmail or Google Cloud Exports) in your OS credential manager (Windows Credential Manager / Linux Secret Service).
- You may enable **No-retention mode** or permanently delete all local app data at any time in **Settings → Storage & Data Retention**.

## 3. Optional Google API Integrations & Limited Use
If you connect Gmail (`gmail.readonly`) or Google Sheets/BigQuery/Looker Studio:
- Gmail access is strictly inbound and read-only.
- Cloud exports occur only after explicit per-publish approval showing the exact fields and row counts to be sent.
- INTEK-PI's use of information received from Google APIs adheres to the Google API Services User Data Policy, including the Limited Use requirements. *[Verify final wording with legal counsel.]*

## 4. Contact
*[Placeholder — insert official company legal/privacy contact email and physical address.]*
