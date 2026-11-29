# Text2SQL eval harness ("ask the stats", Phase 3)

Design and metrics: `docs/text2sql-eval-design.md`. Eval set: `questions.yaml` (60 items: 49 scored by
result, 11 need a rubric: refusals, clarifications and judgement questions).

| File | What it does |
|---|---|
| `questions.py` | Loads and validates the set (ids, types, SELECT-only reference SQL) |
| `compare.py` | Scores by value: a candidate passes if its result contains the reference answer values (`answer_columns`, with alternatives), whatever its column names. 0.5% numeric tolerance, accent-insensitive text, dates by day |
| `snapshot.py` | Pins the data: `mma.eval_<date>`, shallow clones of the silver tables (metadata only), versions recorded in `snapshots/` |
| `run.py` | Runs a candidate on every item against the snapshot, scores it, writes `results/<run>.json` (scores only, committed) and `runs/<run>.jsonl` (with query results, gitignored) |

```bash
python -m evals.text2sql.snapshot create --name eval_20261129     # once per data version (owner credentials)
python -m evals.text2sql.run --snapshot eval_20261129 --candidate reference     # harness self-check: must be 100%
python -m evals.text2sql.run --snapshot eval_20261129 --candidate evals.text2sql.candidates.single_prompt:make
```

A candidate is `module:factory`; the factory returns an object with `name` and `generate(question) -> {"sql", "answer"}`.
Cost per run: about 100 small statements on the 2X-Small warehouse (a couple of minutes).

Not yet: rubric scoring of the 11 items (LLM judge, checked against owner labels first), MLflow logging.
Questions using `current_date()` (q004, q016) drift slowly even on a pinned snapshot.
