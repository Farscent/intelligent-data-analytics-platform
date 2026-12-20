# IDAP Implementation Guide

IDAP is a capstone application for exploring data quality, cleaning a dataset through an explicit review, and asking questions in everyday language. The four principal screens follow the capstone Figma frames. The plan panels show the structured operations the app actually executes. [Capstone UI mockups](https://www.figma.com/design/Nq933skm5zKpqs5mD7apkK/Intelligent-Data-Analytics-Platform-%E2%80%94-Capstone-UI-Mockups?node-id=0-1)

## Start the application

From the repository root, with Docker running:

```sh
docker compose up --build
```

Open the [Next.js application](http://localhost:3000) and choose **Load Demo Dataset** or **Upload Dataset**. The [FastAPI console](http://localhost:8000/docs) provides interactive requests and response schemas. PostgreSQL uses a named volume so dataset history survives a stop and restart.

### Run on Windows without application containers

Use Python 3.13, Node.js 22, and an existing PostgreSQL 18 database. The example starts by creating the database in Docker, which you can skip if you already have a PostgreSQL connection string.

```powershell
docker compose up -d db
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
$env:DATABASE_URL = "postgresql://idap:idap@127.0.0.1:5433/idap"
.\.venv\Scripts\python.exe -m uvicorn idap.api:app --app-dir backend --reload
```

In a second PowerShell window, with the working directory set to the repository root:

```powershell
Set-Location frontend
npm ci
node node_modules/next/dist/bin/next dev
```

FastAPI creates the tables in the configured database at startup. The database user needs permission to create tables, functions, and triggers in its schema. The example credentials and HTTP endpoints are for local development. The prototype provides one shared workspace and does not implement authentication or multi-tenant authorization.

## Three runnable demos

Run these from the repository root while the API is running. Each command loads a fresh dataset and prints evidence for its phase.

| Phase | Command | What to look for |
|---|---|---|
| 1. Explore and clean | `python demo/run.py 1` | CSV upload, inferred types, statistics, missing counts, row preview, Pearson coefficients, and a median fill. |
| 2. Review and audit | `python demo/run.py 2` | Ordered cleaning operations, before and after row counts, explicit approval, lineage, and a preserved v1 checksum. |
| 3. Ask and execute | `python demo/run.py 3` | A natural-language request becomes a grouped mean over confirmed definitions, computed in DuckDB and logged with an execution ID. |

### Demo in the browser

1. **Phase 1.** Upload `demo/demo_quality.csv`. Open **Data Profile → View Full Column Details**. Inspect `age`, `region`, and the Pearson heatmap. The leading-zero customer IDs should remain text-like categories. The empty age and revenue cells should appear in the missingness report.
2. **Phase 2.** Open **Dataset → Clean Dataset**. Add **Remove duplicate rows**, then **Fill missing values → Median → age**. Preview and approve the two steps. In **History**, select v1 and v2 to inspect both. Download either snapshot as Parquet. Reviewing and approving a restore to v1 creates v3 with the original contents.
3. **Phase 3.** Load the sample sales dataset for known demo definitions. Open **AI Analysis**, enter `Compare average revenue across regions`, and choose **Propose Plan → Execute Analysis**. Compare the Plotly chart with the result table and look up the run in **History**. For your own dataset, use **Settings** to confirm the grouping definition and the metric definition, with **mean** selected for the latter.

## How the system fits together

```mermaid
flowchart LR
    UI[Next.js screens] --> API[FastAPI]
    API --> Ingest[Pandas ingestion and profile]
    Ingest --> DB[(PostgreSQL versions and metadata)]
    API --> Planner[Offline or model planner]
    DB --> Planner
    Planner --> Review[Validated operation plan]
    Review --> UI
    UI -->|Explicit approval| Engine[Pandas transforms or DuckDB analysis]
    Engine --> DB
    Engine -->|Computed results| Plotly[Plotly in the browser]
```

### Phase 1 · What the numbers mean

- **Ingestion.** Supports UTF-8 CSV with a header, the first worksheet of XLSX, and flat scalar Parquet tables. Each upload is limited to 100 MB, 1,000,000 rows, and 200 columns. CSV rows must have the header’s field count. Column names are trimmed and checked for case-insensitive duplicates. Excel formulas use their saved values and depend on the workbook having calculated them.
- **Types.** Blank and whitespace-only values become missing. Literal labels such as `NA` are preserved. The app recognizes booleans, unambiguous ISO dates normalized to UTC, nullable integers, and finite floats. Leading-zero identifiers, numbers outside the supported exact integer range, and mixed-type columns are preserved as strings. A text cardinality rule distinguishes Category from Text after type inference.
- **Statistics.** Numeric columns show observed count, mean, sample standard deviation, minimum, quartiles, median, and maximum. Category, text, date, and boolean columns show observed count, distinct count, most frequent value, and its frequency. The quality score starts at 100 and subtracts missing-cell percentage and duplicate-row percentage, then rounds and floors at zero.
- **Outliers.** The issue report uses Tukey fences at 1.5 times the IQR. Cleaning can use those fences or a three-standard-deviation Z-score. Bounds are based on observed values. An operation requires four observations to calculate bounds. Z-score detection skips constant columns. Removing or clipping outliers preserves missing values.
- **Correlation.** Pearson coefficients use paired nonmissing observations. Constant columns and insufficient overlap produce blank coefficients. The UI displays the first 40 numeric fields in schema order. The API also accepts up to 40 explicit column selections.
- **Cleaning.** The operation menu covers duplicate rows, column selection, missing-row removal, mean/median/mode imputation, IQR and Z-score treatment, standard and min–max scaling, and one-hot or label encoding. Labels are sorted for reproducible encoding. Missing values remain missing during encoding. Constant numeric columns scale to zero.

### Phase 2 · Follow a version

1. An upload creates v1 as a typed Parquet snapshot. Its SHA-256 and computed profile are recorded alongside it.
2. A proposal specifies one input version and an ordered sequence of operations. FastAPI validates the schema and runs the proposed transformation on a working copy to calculate the before and after profiles.
3. Approval checks the original checksum and locks the dataset’s latest-version row. If another plan has already advanced the dataset, the stale approval produces a failed log entry. Otherwise the backend runs the approved operations, compares the resulting profile to the preview, and commits a new snapshot, the head pointer, and the log in one transaction.
4. PostgreSQL triggers block updates and deletes on snapshots and execution logs. Repeating the same decision returns the recorded execution. Restore copies a historical snapshot into a new version after approval. A rejection and a read-only analysis both produce an audit record without creating a dataset version.

### Phase 3 · Follow a question

The offline planner recognizes a documented family of prompts and needs no API key. Try `Explain missing values`, `Remove duplicate rows`, `Fill missing values in age with median`, or `Show total revenue by region`. It resolves exact column names and unique confirmed semantic labels. The app requires confirmed grouping and metric definitions for grouped analyses, plus permission for the requested aggregation. Definitions belong to dataset versions. Cleaning that drops, scales, or encodes a column clears that column’s definition from the next version.

An optional OpenAI-compatible chat-completions provider can extend prompt coverage. Configure `IDAP_LLM_MODEL` and `IDAP_LLM_API_KEY` on the backend, with `IDAP_LLM_URL` for a custom endpoint. Compose reads the same environment variables. The provider receives the request, column names and types, counts from profiling, and confirmed definitions. It receives no uploaded rows. The application validates the returned operation schema, resolves it against the selected version, checks semantics, and waits for a user decision. SQL uses fixed query templates over registered data and selects functions from an internal allowlist. All numerical results come from Pandas or DuckDB.

## Code map

| File | Best place to start when learning about |
|---|---|
| `backend/idap/api.py` | Uploads, routes, request validation, and error responses |
| `backend/idap/data.py` | Type inference, serialization, profiling, outliers, and correlation |
| `backend/idap/operations.py` | Operation schema, cleaning behavior, and fixed DuckDB queries |
| `backend/idap/store.py` and `schema.sql` | Review tickets, database transactions, versions, and audit history |
| `backend/idap/planner.py` | Prompt interpretation, optional provider, and plan validation |
| `frontend/app/page.tsx` | Application state, navigation, and request lifecycles |
| `frontend/app/screens.tsx` and `visuals.tsx` | Screens, stage-by-stage controls, and charts |
| `backend/tests` and `demo/run.py` | Examples of correct outcomes and rejected inputs |

### Trace one request through the code

To follow the median-fill example, start with **Preview Cleaning Plan** in `DatasetScreen`. The frontend sends this body to `POST /datasets/{dataset_id}/plans`:

```json
{
  "version": 1,
  "operations": [
    {"action": "fill_missing", "columns": ["age"], "method": "median"}
  ]
}
```

`api.py` parses the body as a `Proposal`. `Store.propose` loads v1, passes a working copy through `transform`, and saves the before and after profiles under a plan ID. The response supplies the cards in the review panel. Clicking **Approve & Execute** sends `{"approve": true}` to `POST /plans/{plan_id}/decision`. `Store.decide` records the result of `Store.execute`. Follow that execution ID in `GET /datasets/{dataset_id}/history` to see the version and checksums.

To add an operation during development, define its request shape in `Operation`, validate its column requirements, and add the deterministic implementation to `transform` or `analyze`. Add a case to the operation tests, then expose it in the appropriate UI and planner. Manual and conversational plans share the same validation and execution path.

## Functional differences from AutoEDA

| Reference file reviewed | Reference behavior | IDAP implementation |
|---|---|---|
| [main.py](https://github.com/Devang-C/AutoEDA/blob/main/main.py) | Streamlit upload, overview and exploration tabs, session-state preprocessing switches, and spreadsheet export. | Next.js workspace, paged preview, upload validation, saved dataset selection, Parquet export, and PostgreSQL snapshots. |
| [data_analysis_functions.py](https://github.com/Devang-C/AutoEDA/blob/main/data_analysis_functions.py) | Overview, statistics, and visualization helpers. Its classification treats low-cardinality columns as categorical regardless of numeric content. | Type-first profiling, nullable dtypes, numeric histograms, categorical frequency charts, missingness, and a bounded Plotly heatmap. |
| [data_preprocessing_function.py](https://github.com/Devang-C/AutoEDA/blob/main/data_preprocessing_function.py) | Column and row removal, imputation, encoding, scaling, and outlier operations. | Independently implemented operations with validation against the input snapshot, null-aware bounds, ordered review, and persistent execution evidence. |

The platform implements the requested Phase 1 EDA surface. The reference also contains exploratory pair plots, density charts, and stacked categorical charts that are outside that surface. The capstone mockups show generated Python as an execution artifact. IDAP displays approved JSON operations and engine evidence instead. The capstone report also describes container execution and multi-file analytical sessions. This prototype runs fixed operations in the backend and analyzes one selected dataset version at a time.

## Verification

```powershell
$env:PYTHONPATH = "backend"
$env:IDAP_TEST_DATABASE_URL = "postgresql://idap:idap@127.0.0.1:5433/idap"
.\.venv\Scripts\python.exe -m pytest backend/tests -q
Set-Location frontend
node node_modules/typescript/bin/tsc --noEmit
node node_modules/next/dist/bin/next build
```

Without `IDAP_TEST_DATABASE_URL`, pytest runs the ingestion, profiling, cleaning, and planner unit tests and skips PostgreSQL integration tests. With it, each integration test creates and drops its own temporary schema. The tests cover concurrent approval, repeat decisions, source snapshot preservation, database immutability, and erroneous requests. The 100 MB and one-million-row limits are validation thresholds for the prototype. The project has no maximum-size load benchmark.
