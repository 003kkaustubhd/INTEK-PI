# BI Tool & Looker Studio Connection Guide (M8A)

INTEK-PI supports both **Local (zero internet)** and **Cloud (explicit per-publish approval)** export destinations.

## 1. Looker Studio (Cloud — Live Refresh)

### One-time Google Export connection
1. In INTEK-PI, open **Integrations → Google Cloud Exports**.
2. Paste your Google Cloud Desktop OAuth client JSON (same project or separate project from Gmail; ensure **Google Sheets API**, **Google Drive API**, and optionally **BigQuery API** are enabled in Google Cloud Console).
3. Click **Connect Google Exports** and approve in the browser. Credentials are stored separately from Gmail in your OS credential manager (`com.intek.intekpi.exports.google`).

### Publishing & opening in Looker Studio
1. From **Reports** or **Dashboards**, pick **Export to → Looker Studio (Live Dashboard)** (or attach a saved Looker Studio export profile to a scheduled recipe in **Automation**).
2. Review the exact tables, fields, row counts, sample rows, and optional anonymization/pseudonymization in the consent preview dialog, check the approval box, and click **Approve & Publish**.
3. Click the **Open in Looker Studio** link (uses Google's verified Linking API URL carrying only your Sheet/BigQuery resource IDs — never data).
4. In Looker Studio, click **Save and share** to save your live report.
5. On future scheduled runs, the export parks in **Integrations → Awaiting approval**; clicking **Approve & Publish** updates the same Sheet/table in place, and Looker Studio refreshes automatically after its freshness interval (default 15 minutes for Sheets).

---

## 2. Local BI Tools (Zero Internet)

### Power BI Desktop
- **Via Files for BI tools:** Export to **Files for BI tools (CSV & Excel)**. In Power BI Desktop, choose **Get Data → Excel Workbook** (`kpi_bi_dataset.xlsx`) or **Folder** (`%APPDATA%\com.intek.intekpi\bi_exports\files`). Click **Refresh** after future exports.
- **Via Local SQLite DB:** Install the standard SQLite ODBC driver, export to **Local Database for BI tools (SQLite)** (`kpi_bi.sqlite`), and connect via **Get Data → ODBC** (`Driver=SQLite3 ODBC Driver;Database=<path>\kpi_bi.sqlite`). Query `v_department_kpis`, `v_monthly_performance`, and `v_top_employees`.

### Tableau Desktop
- Export to **Files for BI tools (CSV & Excel)** and connect via **Connect → Text file** (`kpi_cleaned_data.csv`) or **Microsoft Excel** (`kpi_bi_dataset.xlsx`).

### Metabase (self-hosted, local)
- Export to **Local Database for BI tools (SQLite)**.
- In Metabase Admin → **Databases → Add database → SQLite**, enter the full path to `kpi_bi.sqlite`. Metabase automatically indexes all tables and analytical views (`v_department_kpis`, `v_monthly_performance`, `v_top_employees`).

### Apache Superset (self-hosted, local)
- Add a SQLAlchemy database connection with URI: `sqlite:////<absolute-path>/kpi_bi.sqlite`.

### Grafana (self-hosted, local)
- With the Grafana SQLite datasource plugin installed, point the datasource path at `kpi_bi.sqlite` and query `monthly_trends` or `v_monthly_performance`.
