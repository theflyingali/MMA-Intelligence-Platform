# Text2SQL eval harness ("ask the stats", Phase 3)

Design and metrics: `docs/text2sql-eval-design.md`. Eval set: `questions.yaml` (60 items: 49 scored by
result, 11 need a rubric: refusals, clarifications and judgement questions).
Held-out set: `questions_holdout.yaml` (12 items), never used to write or tune prompts; run it only on a frozen
prompt with `--questions questions_holdout.yaml`. Saved runs can be scored again after a reference changes with
`--rescore <run ids> --ids <items>` (no new model calls).

| File | What it does |
|---|---|
| `questions.py` | Loads and validates the set (ids, types, SELECT-only reference SQL) |
| `compare.py` | Scores by value: a candidate passes if its result contains the reference answer values (`answer_columns`, with alternatives), whatever its column names. 0.5% numeric tolerance, accent-insensitive text, dates by day |
| `snapshot.py` | Pins the data: `mma.eval_<date>`, shallow clones of the silver tables (metadata only), versions recorded in `snapshots/` |
| `judge.py` | LLM judge for the 11 rubric items (binary checks in `questions.yaml`); `calibrate` compares it with the owner's labels in `labels/rubric_labels.yaml`, `score` judges finished runs |
| `mlflow_log.py` | Logs runs to the workspace MLflow experiment `mma-text2sql-evals`; `backfill` logs older `results/` |
| `report.py` | Mean, range and per-category accuracy per candidate, only for runs on the current eval set version |
| `candidates/` | `single_prompt` (one call, prompts v1 to v3), `answer_step` (v3 SQL, then a reply written from the result), `genie` |
| `run.py` | Runs a candidate on every item against the snapshot, scores it, writes `results/<run>.json` (scores only, committed) and `runs/<run>.jsonl` (with query results, gitignored) |

```bash
python -m evals.text2sql.snapshot create --name eval_20261129     # once per data version (owner credentials)
python -m evals.text2sql.run --snapshot eval_20261129 --candidate reference     # harness self-check: must be 100%
python -m evals.text2sql.run --snapshot eval_20261129 --candidate evals.text2sql.candidates.single_prompt:make
```

A candidate is `module:factory`; the factory returns an object with `name` and `generate(question) -> {"sql", "answer"}`.
Cost per run: about 100 small statements on the 2X-Small warehouse (a couple of minutes).

```bash
python -m evals.text2sql.run --snapshot eval_20261129 --candidate <spec> --repeats 3 --judge --mlflow
python -m evals.text2sql.judge calibrate      # before trusting the judge: agreement with owner labels
python -m evals.text2sql.report
```

The judge is not trusted until `calibrate` shows at least 90% agreement with the owner's labels.
The harness runs with owner credentials, so it blocks data-changing SQL itself, as well as bronze and raw access.
Questions using `current_date()` (q004, q016) drift slowly even on a pinned snapshot.
