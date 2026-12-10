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
import hashlib
import importlib
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .compare import score
from .questions import QUESTIONS_FILE, Item, load
from .snapshot import SNAPSHOT_DIR, client

HERE = Path(__file__).parent
RUNS_DIR, RESULTS_DIR = HERE / "runs", HERE / "results"
HEAD_ROWS = 10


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
LEADING_COMMENTS = re.compile(r"\A(\s*(/\*.*?\*/|--[^\n]*(\n|\Z)))+\s*", re.S)
# Statements that change data or objects. The client only accepts SELECT or WITH first, but `WITH ... INSERT`
# is valid Spark SQL, and the harness runs with the owner's credentials, so writes are blocked here as well.
WRITES = re.compile(r"\b(insert\s+(into|overwrite)|update\s+\S+\s+set|delete\s+from|merge\s+into|"
                    r"(drop|create|alter|truncate|replace)\s+(table|view|schema|database|function)|grant|revoke|"
                    r"optimize|vacuum|copy\s+into)\b", re.I)


def _query(c: Any, sql: str | None, snapshot: str | None = None) -> tuple[Any, str | None, float]:
    """Run read-only on the snapshot. A candidate that names mma.silver is pointed at the snapshot; one that
    touches bronze, raw or landing data fails (a rule violation, counted as a wrong answer)."""
    if not sql:
        return None, "no SQL", 0.0
    if FORBIDDEN.search(sql):
        return None, "rule violation: query touches bronze, raw or system tables", 0.0
    if WRITES.search(sql):
        return None, "rule violation: query writes or changes data", 0.0
    sql = LEADING_COMMENTS.sub("", sql)  # the client checks the first word is SELECT or WITH
    if snapshot:
        sql = re.sub(r"\bmma\.silver\.", f"mma.{snapshot}.", sql, flags=re.I)
    started = time.monotonic()
    try:
        return c.query(sql, row_limit=1000), None, time.monotonic() - started
    except Exception as exc:  # noqa: BLE001 - any failure is a failed answer, recorded with its message
        return None, str(exc)[:300], time.monotonic() - started


def rubric_result(c: Any, sql: str | None, snapshot: str, run_sql: Callable[..., Any] | None = None) -> dict[str, Any]:
    """What the user would see for a rubric item: the head of the candidate's result, or its error."""
    if not sql:
        return {"sql_ok": None}
    got, err, q_s = (run_sql or _query)(c, sql, snapshot)
    if got is None:
        return {"sql_ok": False, "query_error": err, "query_s": round(q_s, 2)}
    return {"sql_ok": True, "query_s": round(q_s, 2), "result_rows": len(got), "result_columns": [str(x) for x in got.columns],
            "result_head": [[str(v) for v in r] for r in got.head(HEAD_ROWS).itertuples(index=False)]}


def auto_score(c: Any, item: Item, sql: str | None, snapshot: str, run_sql: Callable[..., Any] | None = None) -> dict[str, Any]:
    ref, ref_err, _ = _query(c, item.reference_sql)
    if ref_err:
        raise RuntimeError(f"{item.id}: reference SQL failed on {snapshot}: {ref_err}")
    got, err, q_s = (run_sql or _query)(c, sql, snapshot)
    s = score(item.answer_type, ref, got, item.answer_columns)
    return {"scored": True, "sql_ok": got is not None, "correct": s.correct, "reason": err or s.reason,
            "top3_in_order": s.top3_in_order, "query_s": round(q_s, 2),
            "result_head": None if got is None else got.head(3).astype(str).values.tolist()}


def rescore(run_ids: list[str], ids: set[str]) -> None:
    """Score saved runs again on items whose reference changed, from the SQL each candidate already wrote
    (no new model calls). The summary then records the current eval set version."""
    for run_id in run_ids:
        details_file, summary_file = RUNS_DIR / f"{run_id}.jsonl", RESULTS_DIR / f"{run_id}.json"
        details = [json.loads(line) for line in details_file.read_text(encoding="utf-8").splitlines() if line]
        old = json.loads(summary_file.read_text())
        questions_file = HERE / old.get("questions_file", QUESTIONS_FILE.name)
        items = {i.id: i for i in load(questions_file)}
        c = client(schema=old["snapshot"])
        for row in details:
            if row["id"] in ids and items[row["id"]].auto_scored:
                before = row.get("correct")
                row.update(auto_score(c, items[row["id"]], row.get("sql"), old["snapshot"]))
                print(f"{run_id} {row['id']}: {before} -> {row['correct']}", flush=True)
        details_file.write_text("".join(json.dumps(d, default=str) + "\n" for d in details), encoding="utf-8")
        info = {"name": old["snapshot"], "source_versions": old["source_versions"]}
        new = summarise(run_id, old["candidate"], info, details, questions_file=questions_file)
        summary_file.write_text(json.dumps({**new, "tokens": old["tokens"], "rubric": old.get("rubric"),
                                            "rescored": sorted(ids)}, indent=1) + "\n")


def run(snapshot: str, candidate_spec: str, ids: set[str] | None = None, judge: Any = None,
        cand: Any = None, questions_file: Path = QUESTIONS_FILE) -> dict[str, Any]:
    info = json.loads((SNAPSHOT_DIR / f"{snapshot}.json").read_text())
    items = [i for i in load(questions_file) if not ids or i.id in ids]
    cand = cand or load_candidate(candidate_spec, items)
    c = client(schema=snapshot)
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{cand.name}"
    # Candidates that look at their own result (answer step) run SQL through the harness, with the same guards
    # and snapshot; the result is cached so scoring reuses it instead of running the statement again.
    cache: dict[str, tuple[Any, str | None, float]] = {}

    def run_sql(conn: Any, sql: str | None, snap: str | None = snapshot) -> tuple[Any, str | None, float]:
        if sql not in cache:
            cache[sql] = _query(conn, sql, snap)
        return cache[sql]

    if hasattr(cand, "bind_executor"):
        cand.bind_executor(lambda sql: run_sql(c, sql)[:2])
    RUNS_DIR.mkdir(exist_ok=True)
    details = []
    for item in items:
        cache.clear()
        t0 = time.monotonic()
        try:
            out = cand.generate(item.question) or {}
        except Exception as exc:  # noqa: BLE001
            out = {"sql": None, "error": f"generate failed: {exc}"[:300]}
        gen_s = time.monotonic() - t0
        row: dict[str, Any] = {"id": item.id, "category": item.category, "difficulty": item.difficulty,
                               "answer_type": item.answer_type, "sql": out.get("sql"), "answer": out.get("answer"), "draft": out.get("draft"), "repairs": out.get("repairs"), "usage": out.get("usage"),
                               "generate_s": round(gen_s, 2)}
        if item.auto_scored:
            row.update(auto_score(c, item, out.get("sql"), snapshot, run_sql))
        else:
            row.update(scored=False, correct=None, reason="needs a rubric", **rubric_result(c, out.get("sql"), snapshot, run_sql))
            if judge is not None and item.rubric:
                row.update(judge(item, row))
                row["reason"] = f"rubric {row.get('rubric_checks')}"
        details.append(row)
        verdict = ("PASS" if row["correct"] else "FAIL") if row["scored"] else \
            {True: "RUBRIC PASS", False: "RUBRIC FAIL"}.get(row.get("rubric_pass"), "RUBRIC")
        print(f"{item.id} {verdict}  {row['reason'][:90]}", flush=True)

    with (RUNS_DIR / f"{run_id}.jsonl").open("w", encoding="utf-8") as fh:
        for d in details:
            fh.write(json.dumps(d, default=str) + "\n")
    summary = summarise(run_id, cand.name, info, details, judge.name if judge is not None else None, questions_file)
    if not ids:  # only full runs are committed and compared; a subset would skew the report
        RESULTS_DIR.mkdir(exist_ok=True)
        (RESULTS_DIR / f"{run_id}.json").write_text(json.dumps(summary, indent=1) + "\n")
    return summary


def summarise(run_id: str, candidate: str, info: dict[str, Any], details: list[dict[str, Any]],
              judge: str | None = None, questions_file: Path = QUESTIONS_FILE) -> dict[str, Any]:
    scored = [d for d in details if d["scored"]]
    judged = [d for d in details if not d["scored"] and d.get("rubric_pass") is not None]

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
                       "completion": sum(int(u.get("completion_tokens", 0) or 0) for u in usage)}, "questions_file": questions_file.name,
            "questions_sha": hashlib.sha256(questions_file.read_bytes()).hexdigest()[:12],
            "snapshot": info["name"], "source_versions": info["source_versions"],
            "execution_accuracy": acc(scored), "by_category": by["category"], "by_difficulty": by["difficulty"],
            "valid_sql_rate": round(sum(d["sql_ok"] for d in scored) / len(scored), 3) if scored else None,
            "rubric_items": [d["id"] for d in details if not d["scored"]],
            "rubric": None if judge is None else {
                "judge": judge, "n": len(judged), "passed": sum(bool(d["rubric_pass"]) for d in judged),
                "accuracy": round(sum(bool(d["rubric_pass"]) for d in judged) / len(judged), 3) if judged else None,
                "judge_errors": [d["id"] for d in details if not d["scored"] and d.get("judge_error")],
                "failed": [d["id"] for d in judged if not d["rubric_pass"]]},
            "failed": [d["id"] for d in scored if not d["correct"]],
            "generate_seconds_p50": gen[len(gen) // 2] if gen else None,
            "generate_seconds_p95": gen[int(len(gen) * 0.95)] if gen else None}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--snapshot", required=True)
    p.add_argument("--candidate", default="reference")
    p.add_argument("--ids", default=None, help="comma-separated ids, e.g. q001,q015")
    p.add_argument("--repeats", type=int, default=1, help="run the candidate this many times (compare on the mean)")
    p.add_argument("--judge", action="store_true", help="score the rubric items with the LLM judge")
    p.add_argument("--mlflow", action="store_true", help="log each run to the MLflow experiment (see mlflow_log.py)")
    p.add_argument("--questions", default=QUESTIONS_FILE.name,
                   help="eval set file in this folder, e.g. questions_holdout.yaml (held out: frozen prompts only)")
    p.add_argument("--rescore", default=None, help="comma-separated saved run ids to score again on --ids")
    args = p.parse_args(argv)
    if args.rescore:
        rescore(args.rescore.split(","), set(args.ids.split(",")))
        return 0
    judge = None
    if args.judge:
        from .judge import Judge
        judge = Judge()
    questions_file = HERE / args.questions
    cand = load_candidate(args.candidate, load(questions_file))
    for n in range(args.repeats):
        summary = run(args.snapshot, args.candidate, set(args.ids.split(",")) if args.ids else None, judge, cand,
                      questions_file)
        if args.mlflow:
            from .mlflow_log import log_run
            log_run(summary, RUNS_DIR / f"{summary['run_id']}.jsonl", cand)
        print(json.dumps({k: summary[k] for k in ("run_id", "execution_accuracy", "valid_sql_rate", "failed", "rubric")},
                         indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
