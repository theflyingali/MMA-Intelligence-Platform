# Scheduled bronze and silver job

`databricks.yml` here defines one job, `ufcal-bronze-silver`, with three serverless tasks:

| Task | Runs | Fails when |
|---|---|---|
| `bronze` | `../bronze/run_bronze.py` into `mma.bronze` (incremental via the ingest log; one retry) | a Spark or I/O error |
| `silver` | `../silver/run_silver.py`, `mma.bronze` to `mma.silver` (incremental; no retry) | a data error, e.g. `ufc_title_events.csv` missing or a curated title event that does not match the bouts |
| `check` | `check_silver.py` (read-only) | more `title_reign` rows end `unrecorded` than `max_unrecorded` (default 0): a new vacancy to add to the curated file |

It has no schedule. `ufcalendar-incremental` (root `databricks.yml`) starts it through its `refresh` task
after each successful ingest, so new data reaches silver about 3 minutes after landing. A failed task fails
this job, the `refresh` task and the incremental run, and emails the deploying user (both jobs have
`on_failure` notifications). The backfill does not trigger it; after a backfill run this job by hand.

The bundle uploads `../bronze`, `../silver` and this folder (`sync.paths`), and includes the curated CSVs in
`silver/ufcal_silver/data/` explicitly because the root `.gitignore` excludes `data/`.

## Parameters (job parameters; override with `--params` or "Run now with different parameters")
| Name | Default | Notes |
|---|---|---|
| `bronze_schema`, `silver_schema` | `bronze`, `silver` | the real tables |
| `max_events` | `0` | 0 = all; a positive number is a subset test |
| `quiet_minutes` | `0` | bronze skips files modified this recently. 0 is safe after ingest; use 10 by hand if a laptop or backfill run may still be writing |
| `full_refresh` | `false` | rebuild silver from bronze after a cleaning-rule change (about 2 minutes) |
| `dry_run` | `false` | bronze and silver report and write nothing; `check` still reads the current silver |
| `max_unrecorded` | `0` | raise temporarily only if a known gap cannot be curated yet |

## Cost
Per run, with nothing or little new: roughly 1 to 3 minutes of serverless compute (bronze under a minute,
silver 65 to 110 s, check a few seconds). About 10 scheduled runs a month. Two tasks at most run at once
(the parent's `refresh` task waits on one child task), within the Free Edition limit of 5.

## Deploy (Mac, profile `mma`)
Order matters: this bundle first, because the root bundle looks the job up by name.

```bash
cd transform
databricks bundle validate -p mma
databricks bundle deploy -p mma
```

Then dry run, real run, and checks: see `docs/status.md` (deployment checklist) or the commands below.

```bash
databricks bundle run bronze_silver -p mma --params dry_run=true
databricks bundle run bronze_silver -p mma
```

Finally redeploy the root bundle to add the `refresh` task:

```bash
cd ..
databricks bundle validate -p mma
databricks bundle deploy -p mma
```

## Fixing a failure
- `check` failed: the run output lists the reigns ending `unrecorded`. Add the vacancy, strip or promotion
  to `silver/ufcal_silver/data/ufc_title_events.csv` (source: Wikipedia's list of UFC champions), redeploy
  this bundle, and rerun this job.
- `silver` failed on a curated event: the error names the date, fighter and holder. Fix the CSV row, redeploy,
  rerun.
- Rerunning only this job is safe: bronze skips loaded files and silver only processes newer bronze rows.
