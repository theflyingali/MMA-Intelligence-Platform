"""Run the Text2SQL eval set against a candidate and score it.

    python -m evals.text2sql.run --snapshot eval_20261129 --candidate reference      # checks the harness: 100%
    python -m evals.text2sql.run --snapshot eval_20261129 --candidate evals.text2sql.candidates.mine:make --ids q001,q015

A candidate is `module:factory`; the factory returns an object with `name` and
`generate(question: str) -> dict` giving at least `sql` (str or None) and optionally `answer` (text).
Reference and candidate SQL both run on the pinned snapshot schema, read-only (SELECT only, row and time caps).

Output: per-item details in `runs/<run_id>.jsonl` (gitignored: they hold query results) and a summary with
scores only in `results/<run_id>.json` (committed, so runs can be compared over time).
Cost: one reference and one candidate statement per auto-scored item (about 100 small statements).
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .compare import score
from .questions import QUESTIONS_FILE, Item, load
from .snapshot import SNAPSHOT_DIR, client

HERE = Path(__file__).parent
RUNS_DIR, RESULTS_DIR = HERE / "runs", HERE / "results"


class ReferenceCandidate:
    """Answers with the reference SQL: a run with it must score 100%, or the harness or the set is wrong."""

    name = "reference"

    def __init__(self, items: list[Item]) -> None:
        self._sql = {i.question: i.reference_sql for i in items}

    def generate(self, question: str) -> dict[str, Any]:
        return {"sql": self._sql.get(question)}


def load_candidate(spec: str, items: list[Item]) -> Any:
    if spec == "reference":
        return ReferenceCandidate(items)
    module, _, factory = spec.partition(":")
    return getattr(importlib.import_module(module), factory or "make")()


FORBIDDEN = re.compile(r"\b(bronze|raw|landing|information_schema)\b", re.I)


def _query(c: Any, sql: str | None, snapshot: str | None = None) -> tuple[Any, str | None, float]:
    """Run read-only on the snapshot. A candidate that names mma.silver is pointed at the snapshot; one that
    touches bronze, raw or landing data fails (a rule violation, counted as a wrong answer)."""
    if not sql:
        return None, "no SQL", 0.0
    if FORBIDDEN.search(sql):
        return None, "rule violation: query touches bronze, raw or system tables", 0.0
    if snapshot:
        sql = re.sub(r"\bmma\.silver\.", f"mma.{snapshot}.", sql, flags=re.I)
    started = time.monotonic()
    try:
        return c.query(sql, row_limit=1000), None, time.monotonic() - started
    except Exception as exc:  # noqa: BLE001 - any failure is a failed answer, recorded with its message
        return None, str(exc)[:300], time.monotonic() - started


def run(snapshot: str, candidate_spec: str, ids: set[str] | None = None) -> dict[str, Any]:
    info = json.loads((SNAPSHOT_DIR / f"{snapshot}.json").read_text())
    items = [i for i in load() if not ids or i.id in ids]
    cand = load_candidate(candidate_spec, load())
    c = client(schema=snapshot)
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{cand.name}"
    RUNS_DIR.mkdir(exist_ok=True)
    details = []
    for item in items:
        t0 = time.monotonic()
        try:
            out = cand.generate(item.question) or {}
        except Exception as exc:  # noqa: BLE001
            out = {"sql": None, "error": f"generate failed: {exc}"[:300]}
        gen_s = time.monotonic() - t0
        row: dict[str, Any] = {"id": item.id, "category": item.category, "difficulty": item.difficulty,
                               "answer_type": item.answer_type, "sql": out.get("sql"), "answer": out.get("answer"), "usage": out.get("usage"),
                               "generate_s": round(gen_s, 2)}
        if item.auto_scored:
            ref, ref_err, _ = _query(c, item.reference_sql)
            if ref_err:
                raise RuntimeError(f"{item.id}: reference SQL failed on {snapshot}: {ref_err}")
            got, err, q_s = _query(c, out.get("sql"), snapshot)
            s = score(item.answer_type, ref, got, item.answer_columns)
            row.update(scored=True, sql_ok=got is not None, correct=s.correct, reason=err or s.reason, top3_in_order=s.top3_in_order,
                       query_s=round(q_s, 2), result_head=None if got is None else got.head(3).astype(str).values.tolist())
        else:
            row.update(scored=False, correct=None, reason="needs a rubric")
        details.append(row)
        print(f"{item.id} {'PASS' if row['correct'] else 'FAIL' if row['scored'] else 'RUBRIC'}  {row['reason'][:90]}",
              flush=True)

    with (RUNS_DIR / f"{run_id}.jsonl").open("w", encoding="utf-8") as fh:
        for d in details:
            fh.write(json.dumps(d, default=str) + "\n")
    summary = summarise(run_id, cand.name, info, details)
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / f"{run_id}.json").write_text(json.dumps(summary, indent=1) + "\n")
    return summary


def summarise(run_id: str, candidate: str, info: dict[str, Any], details: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [d for d in details if d["scored"]]

    def acc(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        return {"n": n, "correct": sum(bool(r["correct"]) for r in rows),
                "accuracy": round(sum(bool(r["correct"]) for r in rows) / n, 3) if n else None}

    by: dict[str, dict[str, Any]] = {}
    for key in ("category", "difficulty"):
        groups: dict[str, list] = defaultdict(list)
        for d in scored:
            groups[d[key]].append(d)
        by[key] = {k: acc(v) for k, v in sorted(groups.items())}
    gen = sorted(d["generate_s"] for d in details)
    usage = [d.get("usage") or {} for d in details]
    return {"run_id": run_id, "candidate": candidate,
            "tokens": {"prompt": sum(int(u.get("prompt_tokens", 0) or 0) for u in usage),
                       "completion": sum(int(u.get("completion_tokens", 0) or 0) for u in usage)}, "questions_file": QUESTIONS_FILE.name,
            "snapshot": info["name"], "source_versions": info["source_versions"],
            "execution_accuracy": acc(scored), "by_category": by["category"], "by_difficulty": by["difficulty"],
            "valid_sql_rate": round(sum(d["sql_ok"] for d in scored) / len(scored), 3) if scored else None,
            "rubric_items": [d["id"] for d in details if not d["scored"]],
            "failed": [d["id"] for d in scored if not d["correct"]],
            "generate_seconds_p50": gen[len(gen) // 2] if gen else None,
            "generate_seconds_p95": gen[int(len(gen) * 0.95)] if gen else None}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--snapshot", required=True)
    p.add_argument("--candidate", default="reference")
    p.add_argument("--ids", default=None, help="comma-separated ids, e.g. q001,q015")
    args = p.parse_args(argv)
    summary = run(args.snapshot, args.candidate, set(args.ids.split(",")) if args.ids else None)
    print(json.dumps({k: summary[k] for k in ("run_id", "execution_accuracy", "valid_sql_rate", "failed")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
