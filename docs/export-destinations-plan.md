# Export Destinations Plan (M0)

Date: 2026-11-26 · Status: **Proposal, awaiting owner decision**

Legend: **[V]** verified in documentation fetched 2026-11-26 · **[I]** inference from verified text · **[U]** from general knowledge or unverified; confirm in M8A before building.

## 1. Looker Studio

### 1.1 The core constraint
Looker Studio runs in Google's cloud and cannot read a file from the user's disk or reach `localhost` **[I]**. Its documented data-source list includes Google Sheets, BigQuery, Cloud Storage, MySQL/PostgreSQL/SQL Server, CSV upload, Excel and community connectors ([connector list](https://support.google.com/looker-studio/answer/6370296) via the Data Studio docs nav). So **data must be placed somewhere Google can reach**, and that is always a cloud export. A Looker Studio export is therefore never "local".

### 1.2 Data path options

| Path | How | Refresh behavior | Cost / limits | Privacy / residency |
|---|---|---|---|---|
| **A. Google Sheets** (MVP) | App writes tables into a Sheet in the *user's own* Google account via Sheets API; Looker Studio's Google Sheets connector reads it | Sheets connector cache defaults to **15 min**, selectable 15 min / 1 h / 4 h / 12 h **[V]** ([data freshness](https://support.google.com/looker-studio/answer/7020039)). Looker Studio sees changes after our next write plus cache expiry | Free. Sheets API quota e.g. 300 reads/min/project, ~2 MB recommended payload per request **[V]** ([limits](https://developers.google.com/workspace/sheets/api/limits)). Spreadsheet cell cap of about 10 million cells **[U]**. Fine for KPI summaries, poor for raw employee-level history | Data sits in the user's Google account. Sheet location is determined by Google; customers cannot pick a region unless their Workspace edition offers data-regions **[U]** |
| **B. BigQuery** (phase 2) | App loads tables into a dataset in the *user's own* Google Cloud project; Looker Studio's BigQuery connector reads them | BigQuery connector freshness 1–50 min or 1–12 h **[V]** (same page). Linking API can point at table or custom SQL | Needs a Cloud project. **BigQuery sandbox (no billing) deletes all tables after 60 days and does not support DML or streaming [V]** ([sandbox docs](https://cloud.google.com/bigquery/docs/sandbox)), so live dashboards need a billing-enabled project. Free tier of 1 TiB of queries/month still applies **[V]**; storage and query pricing per [pricing](https://cloud.google.com/bigquery/pricing) **[V page fetched; not itemized]** | **Dataset location is chosen at creation [U]**, which gives real data-residency control (e.g. an EU or Mumbai region). Better for larger data and governance, harder to set up |
| **C. Google Cloud Storage CSV** | Upload CSV to a bucket; GCS connector | Minutes/hours **[V]** | Needs a billing-enabled project | Residency by bucket location **[U]** |
| **D. Community connector** | Custom Apps Script connector, published to Looker Studio | Varies | Free to build; sharing/publishing process ([docs](https://developers.google.com/looker-studio/connector)). Needs a **hosted API** for the connector to call; it cannot call a local machine **[I]** | We would need to run a server that holds the data: contradicts local-first. **Rejected** |
| **E. Manual CSV upload** (fallback) | User exports CSV (`files` destination) and uploads in Looker Studio ("Upload CSV files") | Never automatic | Free; file size limits apply **[U]** | The user uploads manually, which is a user action, not our network traffic. **Zero engineering; always works** |

### 1.3 Linking API: verified
Google documents a **Linking API** ([reference](https://developers.google.com/looker-studio/integrate/linking-api), last updated 2026-04-30) **[V]**:

- Base URL form `https://datastudio.google.com/reporting/create?<params>` (the doc still shows the datastudio.google.com host; `lookerstudio.google.com` redirects, **[U]**).
- It **creates a new report as a copy of a template report** (`c.reportId`) and lets the URL replace or update the template's data sources. It is used from a web browser (user clicks a link or is redirected). **There is no server-to-server call that creates a report; the user must open the URL and accept the new report.**
- **Sheets connector parameters [V]:** `ds.<alias>.connector=googleSheets`, `spreadsheetId`, `worksheetId` (both required when `connector` is set), optional `hasHeader`, `includeHiddenCells`, `includeFilteredCells`, `range`, `refreshFields`.
- **BigQuery connector parameters [V]:** `connector=bigQuery`, `type=TABLE` with `projectId`, `datasetId`, `tableId` (optional `billingProjectId`, `isPartitioned`), or `type=CUSTOM_QUERY` with `sql`.
- Other useful parameters: `r.reportName`, `c.mode=view|edit`, `c.pageId`, and the `ds.*` wildcard alias. A blank or "default" report is possible without a template, but we want a designed template.
- **Credentials [V]:** a data source created through the Linking API uses the credentials of **the user who clicked the URL**, and that user must have access to the underlying data (the Sheet or table). It does not alter existing sharing settings. A template that uses *reusable* data sources in "update" mode requires users to have view access to them; "replace" mode (when `connector` is set) does not.
- **What this gives us:** after a successful publish, the app can show a button "Open in Looker Studio" that opens a Linking API URL containing the published Sheet or table identifiers. The URL carries IDs only, never data. Because the new report copies a **template we author once**, we must build and share that template report (and keep its fields stable; the doc's `refreshFields` section explains field-compatibility traps).
- **What it does not do:** it cannot publish to Looker Studio without the user's browser, cannot create a report with no template unless we accept a blank/default one, and I found no documented public API for building report layouts programmatically. **[U: confirm no such API exists before ruling out]**
- Warning: web-search summaries returned **incorrect parameter names** (for example `ds0.type=GOOGLE_SHEETS`). Do not use them; use the table above.

**Live refresh:** the user opens the report once; afterwards each scheduled publish updates the same Sheet/table, and Looker Studio picks up new data after its freshness window. No re-linking needed.

### 1.4 Recommended Looker Studio flow
1. User connects Google (separate authorization from Gmail) and approves an export profile.
2. App shows the **consent preview** (section 5): exact tables, row counts, destination.
3. On approval, app creates or updates the Sheet (Phase 1) or BigQuery table (Phase 2).
4. App shows "Open in Looker Studio" (Linking API URL pointing at our template), first time only.
5. Scheduled runs wait in the **Awaiting approval** queue (rule), publish on one click, and Looker Studio refreshes by itself.

## 2. Survey of other BI tools

Columns: how data can arrive **locally** (no internet), via **cloud API**, whether it **needs any cloud**, and licensing. Verification tags are per row.

| Tool | Local handoff | Cloud API | Works with no cloud? | Integration cost / license | Notes |
|---|---|---|---|---|---|
| **Power BI Desktop** | Reads CSV, Excel, folders, and databases via ODBC/ODBC-based drivers; a SQLite file via an ODBC driver (user installs driver) **[U]**; Parquet **[U]** | n/a for Desktop | **Yes.** Desktop authoring is free and works offline **[U]** | Desktop is free proprietary (Microsoft terms); no redistribution. Integration cost: documentation plus clean files | [Desktop data sources](https://learn.microsoft.com/en-us/power-bi/connect-data/desktop-data-sources). The fetched page did not itemize connectors, so confirm in M8A |
| **Power BI Service** | Publishing from Desktop (manual) | REST API: push datasets, imports, refresh. Needs Microsoft Entra app and a paid license (Pro/PPU/Fabric) **[U]** | **No** | Microsoft API terms; paid licenses for end users | Later phase; per-publish approval applies |
| **Tableau Desktop** | `.hyper` extracts built locally with the **Hyper API** (Python/C++/Java, **Windows/Linux/macOS**), opened directly in Desktop; Hyper can also read CSV/Parquet **[V]** ([Hyper API](https://help.tableau.com/current/api/hyper_api/en-us/index.html)) | n/a | **Yes** | **Tableau Desktop is paid.** Hyper API is proprietary Salesforce software under its own terms, **not** open source; check redistribution rights before bundling **[U]** | Local `.hyper` is a strong handoff for Tableau users |
| **Tableau Cloud / Server** | n/a | Publish `.hyper` via Tableau Server REST API / TSC library **[V]** | **No** | Paid; customer-provided credentials | Later phase |
| **Metabase** | Connects to databases incl. SQLite **[U]**; user runs Metabase beside our SQLite file | Metabase API **[U]** | **Yes** (self-hosted JVM) | **AGPL** open-source edition, with commercial license options **[V]** ([license](https://www.metabase.com/license/)). **We must not bundle or modify it**; handoff of a database file is fine | Handoff = document how to point Metabase at our local database |
| **Apache Superset** | Connects via SQLAlchemy URIs (SQLite, DuckDB via driver) **[U]**; heavy server | Superset REST API **[U]** | **Yes** | **Apache-2.0** (GitHub API); free | Heavy to run; users self-host |
| **Grafana** | SQLite only via a community plugin **[U]**; designed for time-series | HTTP API | Yes (self-hosted) | **AGPL-3.0** **[V]** ([licensing](https://grafana.com/licensing/)) | Poor fit for HR KPIs; low priority |
| **Qlik** | Qlik Sense Desktop availability **[U]**, needs verification; reads CSV/Excel | Qlik Cloud APIs for data and apps ([qlik.dev](https://qlik.dev/)) **[V]** | Local only via legacy Desktop **[U]** | Proprietary, paid licenses | Later, if a customer asks |
| **Zoho Analytics** | None (cloud product) | **REST API v2** (import data, REST-based, SDKs in Python and others) **[V]** ([API intro](https://www.zoho.com/analytics/api/)) | **No** | Free tier limited; proprietary terms; data lives in Zoho's regional data centers **[U]** | Cloud export only |

**Free to integrate with:** CSV/Excel/Parquet/SQLite handoff works with all of them. API-based integrations for Power BI Service, Tableau Cloud, Qlik Cloud and Zoho require the customer's own paid or free accounts, and our code stays under our own license. The only legal red flags are **AGPL** (Metabase, Grafana): never bundle or link. **Hyper API** is proprietary: review terms before bundling.

## 3. Recommended build order

| Priority | Destination | Network | Why |
|---|---|---|---|
| 1 | **Local files**: CSV, XLSX (and Parquet if you approve `pyarrow`) | none | Works with every BI tool, and with manual Looker Studio upload |
| 2 | **Local database**: a SQLite file (standard library, WAL off for export) | none | ODBC/Power BI/Metabase/Superset handoff without the cloud. DuckDB deferred per rules |
| 3 | **Looker Studio via Google Sheets** (+ Linking API open button) | Google Sheets API | Meets the stated need with the smallest cloud footprint and free tier |
| 4 | **Looker Studio via BigQuery** | BigQuery API | Larger data, region control, governed access |
| 5 | Tableau `.hyper` file (local) | none | Valuable if Tableau customers exist; license review first |
| 6 | Power BI Service / Tableau Cloud / Qlik / Zoho | cloud | Only on customer demand; each is a separate OAuth and consent design |
| (doc only) | Metabase, Superset, Grafana | none | Document pointing them at the exported SQLite file; **no integration code, no bundling** |

Default requested in the brief (Looker Studio via Sheets/BigQuery, local files, local database) is confirmed. Suggested refinement: ship **Sheets first and BigQuery second**, because BigQuery needs a billing-enabled customer project to avoid the 60-day sandbox expiry **[V]**.

## 4. Destination interface (design only, no code written)

Each destination is a plugin class registered in `backend/app/exporters/` that implements this contract. The core pipeline never contains destination-specific logic.

```python
# Design sketch (illustrative; do not treat as final)
class ExportDestination(ABC):
    id: str                       # "looker_sheets", "local_csv", "local_sqlite"
    display_name: str
    kind: Literal["local", "cloud"]
    requires_internet: bool       # blocked when Offline mode is ON
    requires_approval: bool       # True for every cloud destination
    config_schema: type[BaseModel]    # per-profile settings, Pydantic

    def validate_config(self, cfg) -> list[Problem]: ...
    def connection_status(self, cfg) -> ConnectionStatus: ...   # no data sent
    def build_preview(self, dataset: ExportDataset, cfg) -> ExportPreview: ...
    def publish(self, preview_id: str, approval: Approval) -> PublishResult: ...
    def revoke_or_delete(self, result: PublishResult) -> None: ... # data-deletion control
```

- **`ExportDataset`**: the named tables the pipeline produces (e.g. `employee_summary`, `department_summary`, `kpi_analysis`, `monthly_trends`, `data_quality`), as Pandas frames with a declared column schema and sensitivity tags (identifier, personal, aggregate).
- **`ExportPreview`**: **exactly** what will be sent: destination host and account, per table the columns, row count, a sample of masked rows, the scope or permissions used, and a hash of the payload. The consent screen shows this verbatim, and the approval records the hash so the audit log proves what was sent.
- **`Approval`**: user, timestamp, preview hash. `publish()` refuses to run if the payload hash differs from the approved preview, or if `requires_approval` is true and no approval exists. Scheduled runs create an *Awaiting approval* item; they never publish by themselves.
- **Capabilities** (`supports_incremental`, `max_rows`, `supports_live_refresh`, `supports_delete`) drive the UI and error messages.
- **Offline mode:** the registry hides or disables any destination with `requires_internet`; a network guard in the backend blocks the call regardless of UI.
- **Profiles:** `ExportProfile` = destination id + validated config + dataset selection + aggregation level + schedule hint. Stored locally; credentials only in the OS credential manager.
- **Audit log:** every preview, approval, publish, and deletion writes a record (destination, tables, row counts, hash, outcome), **never row contents or secrets**.
- Adding Power BI or Tableau later means one new class plus its config schema and tests, with no pipeline change.

## 5. Exactly what leaves the machine, per cloud option

| Destination | Data sent | Identifying content | Scopes / permissions (confirm in M8A) | Controls |
|---|---|---|---|---|
| **Looker Studio via Sheets** | The tables the user selects, written as worksheet rows (cell values and headers), plus spreadsheet title and our app's file name. Never the original files | **Employee-level rows would include names/IDs/departments/KPI values** if the user selects those tables. Default proposal: **aggregated tables only** (department/month); employee-level only by explicit opt-in, with optional pseudonymised IDs | Sheets API requires a Sheets scope (likely **sensitive**) or Drive's per-file `drive.file` scope (**non-sensitive** and limited to files the app creates) **[U: verify which pairing is sufficient]** | Preview, per-publish approval, delete-sheet control, audit log |
| **Looker Studio via BigQuery** | Same tables loaded into the user's dataset, with load-job metadata in Google Cloud logs | Same | BigQuery scope **[U: sensitivity unknown]** | Same, plus the user chooses the dataset **location (region)** |
| **Looker Studio "Open" link** | The Linking API URL with spreadsheet/table identifiers and a report ID only. **No data** | None | None (browser navigation by the user) | Shown to the user before opening |
| **Manual CSV upload** | Whatever file the user uploads, in the user's own browser | Same as the file | None | User action, not app traffic |
| **Power BI Service (later)** | Dataset rows pushed to the user's workspace via REST | As selected | Entra app permissions **[U]** | Same controls |
| **Tableau Cloud/Server (later)** | `.hyper` extract published via REST | As selected | Tableau personal access token **[U]** | Same controls |
| **Zoho Analytics (later)** | Rows imported via REST into Zoho's regional data center | As selected | OAuth to Zoho **[U]** | Same controls |

Gmail data interplay: because `gmail.readonly` data is subject to Google's *Limited Use* policy (see `gmail-access-plan.md`), exports of KPI data **derived from Gmail attachments** to Google's own services must be an explicit, user-visible feature the user approves. The consent preview and per-publish approval are designed for that.

## 6. Open questions for you
1. **Aggregation default:** may cloud exports default to *aggregated* tables, with employee-level rows only after an explicit opt-in (and pseudonymisation option)?
2. **Parquet:** approve `pyarrow` (Apache-2.0) for Parquet and BigQuery loads, or stay CSV/XLSX-only?
3. **Looker Studio template ownership:** are you happy for us to author and host a Looker Studio *template report* under a Google account you control (its ID goes into the Linking API URL)? It must be shared so customers can copy it.
4. **BigQuery in scope for v1,** or Sheets only first?
5. **Tableau Hyper API / Power BI:** do you want local files only for these (zero license risk) until a customer asks?
6. Will customers have **Google accounts able to create Sheets/BigQuery** (consumer or Workspace)? Workspace admins may restrict third-party apps.

## 7. Sources
- Linking API: https://developers.google.com/looker-studio/integrate/linking-api
- Data freshness: https://support.google.com/looker-studio/answer/7020039
- Data source overview: https://support.google.com/looker-studio/answer/6370296
- Community connectors: https://developers.google.com/looker-studio/connector
- Sheets API limits: https://developers.google.com/workspace/sheets/api/limits
- BigQuery sandbox: https://cloud.google.com/bigquery/docs/sandbox · pricing: https://cloud.google.com/bigquery/pricing
- Power BI Desktop data sources: https://learn.microsoft.com/en-us/power-bi/connect-data/desktop-data-sources
- Tableau Hyper API: https://help.tableau.com/current/api/hyper_api/en-us/index.html
- Metabase licensing: https://www.metabase.com/license/ · Grafana licensing: https://grafana.com/licensing/
- Qlik developer portal: https://qlik.dev/ · Zoho Analytics API: https://www.zoho.com/analytics/api/
- Apache Superset license: GitHub API (`apache/superset`: Apache-2.0)

## 8. Planned: Master Looker Studio Template ("One-Click HTML Report" Style, Enhanced for Audience Clarity)

> **Status:** Planned (do not execute yet). Will be authored and wired via `INTEK_LOOKER_TEMPLATE_ID` when ready.

### Goal
Deliver a **one-click Looker Studio experience** modeled on INTEK-PI's standalone interactive HTML report, redesigned to be **more coherent with the underlying KPI data and immediately clear to non-technical audiences** (executives, HR leaders, department managers).

### Design Principles
1. **Narrative flow (top-to-bottom story):**
   - **Page 1 — Executive Summary:** High-level KPI scorecards (Overall Achievement %, Total Actual vs. Target, Variance %, Active Employees, Departments Tracked) with clear green/amber/red status indicators and plain-English callout subtitles.
   - **Page 2 — Department & KPI Breakdown:** Department comparison (Target vs. Actual + Achievement %), Department × KPI heatmap with intuitive color scale, and top/bottom performers clearly highlighted.
   - **Page 3 — Trends & Distribution:** Monthly/Quarterly achievement trend lines with a 100% target reference line, plus performance distribution histogram so managers immediately see spread and outliers.
   - **Page 4 — Drill-Down & Data Transparency:** Searchable/filterable employee & KPI table (respecting pseudonymization/anonymization settings from the export profile) plus a compact data-freshness / data-quality summary banner.
2. **Audience-first clarity:**
   - Plain-English chart titles and 1-line helper subtitles (e.g., *"Bars above the 100% dashed line exceeded target"*).
   - Consistent units, number formatting (`%`, decimals, currency/counts), and a single unified color palette across all pages.
   - Global filter bar pinned at the top (**Period**, **Department**, **KPI Name**) that coherently filters every chart on the page.
3. **One-click zero-friction binding:**
   - Hosted under an owner-controlled Google account (view/copy enabled) with stable named data source aliases matching INTEK-PI's exported worksheet schema (`dashboard_data`, `department_summary`, `monthly_trends`, `employee_summary`).
   - Bound automatically via `INTEK_LOOKER_TEMPLATE_ID` in the Looker Studio Linking API URL so clicking **Open in Looker Studio** after approval opens a fully styled, live-connected report in one click.


