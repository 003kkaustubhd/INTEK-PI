# INTEK-PI User Guide

INTEK-PI is a local-first desktop application for employee KPI reporting on Windows 10/11 and Linux. All reading, cleaning, KPI calculation, dashboards, and report generation happen on your PC.

## 1. First Launch
On first launch, the **Welcome to INTEK-PI** setup modal asks:
1. **Where to save generated reports** — defaults to **`Desktop\INTEK-PI Reports`** (click **Change folder…** to pick any folder, or change it anytime in **Settings → Storage & Data Retention**).
2. **How you want to start** — **Explore Overview**, **Files or Folder on this PC**, or **Email Attachments (Gmail)**.

## 2. Importing KPI Data
- **Manual Import (Document Manager):** Click **Browse** or paste a file path (CSV, XLSX/XLS, DOCX, PDF, SQLite/SQL, JSON/TXT, or scanned images/PDFs via Tesseract OCR). Original files are never moved or modified.
- **Watched Folders (Document Manager → Watched Folders):** Point INTEK-PI at any folder (e.g., `Downloads\KPI_Reports\`) with optional extension and filename filters (e.g., `*kpi*`).
- **Gmail Import (Email Manager):** Connect your Google account (read-only `gmail.readonly`), search by sender/subject/filename, preview attachments, and download locally.

## 3. Data Processing & KPI Analytics
1. Open **Data Processing** and click **Run Processing**.
2. For any new file layout, confirm the auto-detected column mapping once — INTEK-PI saves it as an approved profile for future runs.
3. Inspect **Cleaning Log** and **Data Quality Issues** (rejected or flagged rows are never silently dropped).
4. Open **KPI Analytics** to review Employee/Department summaries, lineage, and custom KPI formulas.

## 4. Reports & Offline Dashboards
- **Reports:** Generate Excel (8-sheet workbook), CSV bundle (UTF-8 BOM), PDF executive summary, or **Interactive HTML** dashboard — saved directly into `Desktop\INTEK-PI Reports` (or your chosen folder).
- **Dashboards:** Explore interactive offline Plotly charts with Department/Period/Employee/KPI filters, drill-down, and PNG export.

## 5. Unattended Automation
1. Open **Automation → Setup Wizard** to configure your Gmail sender/file filters and confirm layouts once.
2. Link a saved **Looker Studio** (or local BI) profile under **Auto-export** on any recipe card.
3. Register the **Background Worker** so scheduled jobs run even when the app window is closed.
4. Cloud exports pause in **Integrations → Awaiting approval** with a full preview until you click **Approve & Publish**.

## 6. Privacy, Offline Mode & Support
- **Offline mode (Settings → Privacy & Offline Mode):** Blocks all internet traffic immediately, including scheduled Gmail/cloud jobs.
- **No-retention mode:** Processes files in memory and writes only generated reports, leaving zero employee rows in the local database.
- **Data deletion:** Delete per-file datasets, reports, logs, or **Delete everything** in **Settings → Storage & Data Retention**.
- **Diagnostics:** Export a redacted diagnostic JSON bundle in **Settings → Support & Diagnostics** (employee names, emails, paths, and tokens are stripped automatically).
