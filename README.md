# Intelligent Data Analytics Platform

IDAP is a computer science capstone app for checking, cleaning, and exploring spreadsheet data. Upload a file, see what needs attention, and review proposed changes before applying them. You can also ask supported questions in plain English and inspect how the answer was calculated.

## Run it locally

Start Docker Desktop, then run this command from the folder that contains `compose.yaml`.

```sh
docker compose up --build
```

Open the [app](http://localhost:3000) and select **Load Demo Dataset**. The demo uses synthetic sales data and works without an API key. You can also upload a CSV, Excel (`.xlsx`), or Parquet file. The [API documentation](http://localhost:8000/docs) is available while the app is running.

To stop the app, press **Ctrl+C** in that terminal. Docker keeps the saved datasets in a PostgreSQL volume.

## Try the three capstone phases

| Phase | Try this in the app | What to look for |
| --- | --- | --- |
| **1. Explore the data** | Open **Data Profile** and choose **View Full Column Details**. | See column types, missing values, duplicates, outliers, and correlations. |
| **2. Clean and track changes** | Open **Dataset → Clean Dataset**. Add **Remove duplicate rows**, preview the plan, and approve it. | **History** shows the new version, the earlier version, and what changed. |
| **3. Ask a question** | In **AI Analysis**, enter “Compare average revenue across regions.” Propose and execute the plan. | See the operation the app understood and the calculated results by region. |

With the API running, you can also run the three [command-line demos](demo/run.py) using Python.

```sh
python demo/run.py 1
python demo/run.py 2
python demo/run.py 3
```

## How it works

The browser sends your upload or request to FastAPI. Pandas profiles and cleans the data. DuckDB computes grouped analyses, and Plotly draws the charts. PostgreSQL stores dataset versions, proposed operations, and execution history.

The natural-language planner proposes a structured operation. The backend validates it against the dataset and the confirmed column definitions. After you approve execution, the backend computes the result.

| Folder | What you’ll find |
| --- | --- |
| [frontend/](frontend/) | Next.js screens and charts |
| [backend/idap/](backend/idap/) | API, profiling, cleaning, planning, and database code |
| [backend/tests/](backend/tests/) | Tests for uploads, profiling, operations, and version history |
| [demo/](demo/) | Sample data and scripts for the three phases |

[Implementation guide](docs/implementation-guide.md) covers native Windows setup, tests, a walkthrough of a cleaning request, and the comparison with AutoEDA.
