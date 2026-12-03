# INTEK-PI Threat Model (M9)

## 1. System Boundaries & Trust Zones

```
[Untrusted Inputs]                 [Local App Process (User Session)]             [Optional Cloud Egress]
- Local KPI files (CSV/XLSX/PDF)   - Tauri 2 Webview (strict CSP, no internet)    - Gmail API (read-only)
- Watched folders                  - FastAPI Backend (127.0.0.1:ephemeral,        - Google Sheets / BigQuery
- Gmail attachments (read-only)      per-launch 256-bit Bearer token)               (explicit per-publish approval)
                                   - Background Worker (APScheduler, user session)
                                   - SQLite WAL DB (<app_data>, user-only ACL)
                                   - OS Credential Manager (keyring)
```

## 2. STRIDE Analysis & Mitigations

| Threat | Attack Vector | Mitigation Implemented | Residual Risk |
|---|---|---|---|
| **Spoofing** | Local malware or browser page calling localhost API | Per-launch 256-bit CSPRNG `KPI_API_TOKEN` passed via env (not argv), `Authorization: Bearer` required on all `/api/v1/*` routes, `TrustedHostMiddleware` + strict CORS allowlist (`127.0.0.1`, Tauri origins). | Same-user malware with memory-read privileges can inspect process memory (standard OS boundary). |
| **Tampering** | Malicious spreadsheet formulas (`=CMD(...)`), SQL injection in imported `.sql`/`.sqlite`, path traversal | Excel formula-injection escaping (`'`), untrusted SQL/SQLite opened read-only (`mode=ro`) and never executed, file-size and magic-byte validation, Tauri `open_report_folder`/`open_report_file` canonical path confinement, AST-whitelisted KPI formula evaluator (never `eval`). | Zero-day parser bugs in third-party libraries (mitigated by `pip-audit`, `npm audit`, pinned lockfiles). |
| **Repudiation** | Unaudited cloud publishing or silent data drops | Immutable `export_audit_log` (destination, row count, payload hash, approval outcome; never row data), quarantined layout exceptions, data-quality report for every rejected/flagged row. | Local admin can delete SQLite file manually. |
| **Information Disclosure** | Employee PII in logs, unintended outbound traffic, shared-PC file access | Structured log redaction + diagnostic bundle scrubber (tested against sample employee names & tokens), strict Tauri CSP + WebView2 `--proxy-server=http://127.0.0.1:9`, single backend egress guard (`check_egress`) blocked when Offline mode is ON, user-only `<app_data>` permissions (`chmod 0700` / `icacls`), No-retention mode, OS keyring for OAuth tokens. | Unencrypted disk theft if OS disk encryption (BitLocker/LUKS) is disabled (optional SQLCipher evaluated in `docs/privacy-and-offline.md`). |
| **Denial of Service** | Zip bombs, huge spreadsheets, disk exhaustion, crash loops | Per-file size & row limits (`importers/limits.py`), streaming `openpyxl` `write_only=True` > 5k rows, free-disk-space guard before automation runs, single-instance worker lock, React `ErrorBoundary`, backend process supervision & stdin-EOF clean shutdown. | Very large OCR PDFs can be CPU-intensive (mitigated by per-page OCR timeout). |
| **Elevation of Privilege** | Installer or worker requiring Administrator privileges | Current-user Windows NSIS install (`installMode: currentUser`), user-level logon worker (`HKCU\...\Run` / `systemd --user`), deny-all Tauri capabilities (`core:default`, `dialog:allow-open` only; no shell/fs/http/updater plugins). | None identified beyond user-session boundary. |

## 3. Verified Security Controls (M9 Audit)
- Localhost-only binding (`127.0.0.1:0`) with per-launch 256-bit Bearer token.
- Separate OS-keyring credential stores for Gmail (`com.intek.intekpi.gmail`) and Google Exports (`com.intek.intekpi.exports.google`).
- Zero secrets, certificates, or real employee data committed to Git (`.gitignore` + automated scans).
- Zero remote asset/telemetry URLs in `frontend/dist/` and `tauri.conf.json` (build-failing test).
