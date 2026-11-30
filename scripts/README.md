# Scripts

Helpers for running things on Databricks from a cloud session or laptop **without the Databricks CLI**
(the CLI cannot be installed in the cloud environment because GitHub downloads are blocked, so bundles
are deployed from the Mac). The scheduled bronze and silver job lives in `transform/`.

| Script | What it does |
|---|---|
| `run_job_once.py {ingest,bronze,silver} -- <job args>` | Uploads the layer's code to a temporary workspace folder, runs it once on serverless compute, prints the report, deletes the folder. No persistent job is created. |
| `run_sql.py "<sql>" ...` | Runs statements on the SQL warehouse and prints rows. For checks such as counts and duplicate keys. |

Both read `DATABRICKS_HOST` and `DATABRICKS_TOKEN` (or a profile via `DATABRICKS_CONFIG_PROFILE`).
They need `databricks-sdk` (in `requirements-dev.txt`). Nothing here stores or prints credentials.

## Typical use
Always dry-run first: the job defaults are the full-dataset schemas.

```bash
python scripts/run_job_once.py bronze -- --schema=bronze --max-events=0 --dry-run=true
python scripts/run_job_once.py bronze -- --schema=bronze --max-events=0 --max-files=3000   # a capped pass
python scripts/run_job_once.py silver -- --source-schema=bronze --target-schema=silver --dry-run=true
python scripts/run_job_once.py silver -- --source-schema=bronze --target-schema=silver
python scripts/run_job_once.py silver -- --source-schema=bronze --target-schema=silver --full-refresh=true
python scripts/run_sql.py "SELECT count(*) FROM mma.silver.bout"
```

The `ingest` layer runs the UFCalendar ingestion once (same entry point and dependencies as the scheduled job; it
uses API quota and takes the run lock), e.g. to fetch the boards without waiting for the schedule:
`python scripts/run_job_once.py ingest -- --org=ufc,pfl,oktagon,rizin --max-events=10 --boards --budget=100 --rpm=8 --output-dir=/Volumes/mma/raw/landing/ufcalendar --log-dir=/tmp/ufcalendar_logs --secret-scope=mma --dry-run`

Order after new data lands: bronze, then silver. Parameters are documented in `bronze/README.md` and
`silver/README.md`. Observed cost on the full dataset (2026-11-23): bronze about 13 minutes in two passes,
silver 65 to 110 seconds. A failed run prints the error from the run output; the folder is still deleted.
