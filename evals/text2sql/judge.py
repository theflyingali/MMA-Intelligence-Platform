"""LLM judge for the rubric items (refusals, clarifications and judgement questions).

Each rubric item lists binary checks in `questions.yaml` (`rubric`); the item passes only when every check
passes. The judge is a different model family from the candidates (Qwen3.5 against gpt-oss and Llama), so it
does not grade its own style. It must agree with the owner's labels before its scores are trusted:

    python -m evals.text2sql.judge calibrate      # judge vs labels/rubric_labels.yaml: agreement and Cohen's kappa
    python -m evals.text2sql.judge score --runs <run_id>,<run_id> [--mlflow]   # judge finished runs
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests
import yaml

from .questions import Item, load

HERE = Path(__file__).parent
JUDGE_VERSION = "judge_v1"
JUDGE_MODEL = "databricks-qwen35-122b-a10b"
LABELS_FILE = HERE / "labels" / "rubric_labels.yaml"
HEAD_ROWS = 10


def render_response(row: dict[str, Any]) -> str:
    """The candidate's response as the user would see it: text, then SQL and its result (or error)."""
    parts = [f"Assistant text:\n{row.get('answer') or '(none)'}"]
    if row.get("sql"):
        parts.append(f"SQL:\n{row['sql']}")
        if row.get("query_error"):
            parts.append(f"SQL error: {row['query_error']}")
        else:
            cols = row.get("result_columns") or []
            head = row.get("result_head") or []
            table = "\n".join(" | ".join(map(str, r)) for r in [cols, *head]) if head else "(no rows)"
            parts.append(f"Result ({row.get('result_rows', len(head))} rows, first {len(head)} shown):\n{table}")
    else:
        parts.append("No SQL was written.")
    return "\n\n".join(parts)


def build_messages(item: Item, row: dict[str, Any], version: str = JUDGE_VERSION) -> list[dict[str, str]]:
    system = (HERE / "prompts" / f"{version}.md").read_text(encoding="utf-8")
    checks = "\n".join(f"{i}. {c}" for i, c in enumerate(item.rubric, 1))
    user = (f"Question: {item.question}\n\nNotes for the grader: {item.raw.get('interpretation') or 'none'}\n\n"
            f"Checks:\n{checks}\n\n--- Response ---\n{render_response(row)}")
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_verdict(text: str, n_checks: int) -> list[bool]:
    """Pass or fail per check from the judge's JSON; raises if it is missing or the wrong length."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"no JSON in judge reply: {text[:200]}")
    checks = json.loads(m.group(0))["checks"]
    if len(checks) != n_checks:
        raise ValueError(f"judge graded {len(checks)} checks, expected {n_checks}")
    return [bool(c["pass"]) for c in sorted(checks, key=lambda c: int(c.get("check", 0)))]


def _text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") for p in content or [] if isinstance(p, dict) and p.get("type") == "text")


class Judge:
    def __init__(self, model: str = JUDGE_MODEL, version: str = JUDGE_VERSION, max_tokens: int = 6000) -> None:
        self.model, self.version, self.max_tokens = model, version, max_tokens
        self.name = f"{version}__{model}"
        host = os.environ["DATABRICKS_HOST"].strip().rstrip("/")
        self.url = f"{host if host.startswith('http') else 'https://' + host}/serving-endpoints/{model}/invocations"
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {os.environ['DATABRICKS_TOKEN']}"

    def __call__(self, item: Item, row: dict[str, Any]) -> dict[str, Any]:
        body = {"messages": build_messages(item, row, self.version), "temperature": 0, "max_tokens": self.max_tokens}
        last_err = ""
        for attempt in range(3):
            r = self.session.post(self.url, json=body, timeout=180)
            if r.status_code in (429, 503):
                time.sleep(10 * (attempt + 1))
                continue
            if r.status_code != 200:
                raise RuntimeError(f"{self.model} returned HTTP {r.status_code}: {r.text[:200]}")
            reply = _text(r.json()["choices"][0]["message"])
            try:
                checks = parse_verdict(reply, len(item.rubric))
                return {"rubric_checks": checks, "rubric_pass": all(checks), "judge": self.name,
                        "judge_reply": reply[:2000]}
            except (ValueError, KeyError, json.JSONDecodeError) as exc:  # retry a malformed reply
                last_err = str(exc)
        return {"rubric_checks": None, "rubric_pass": None, "judge": self.name, "judge_error": last_err[:300]}


def cohen_kappa(a: list[bool], b: list[bool]) -> float | None:
    n = len(a)
    if not n:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if pe == 1 else round((po - pe) / (1 - pe), 3)


def calibrate(labels_file: Path = LABELS_FILE, judge: Judge | None = None) -> dict[str, Any]:
    """Grade every owner-labelled answer with the judge and compare, per check and per item."""
    from .run import rubric_result
    from .snapshot import client

    data = yaml.safe_load(labels_file.read_text(encoding="utf-8"))
    items = {i.id: i for i in load()}
    judge = judge or Judge()
    c = client(schema=data["snapshot"])
    human, machine, item_h, item_m, disagreements = [], [], [], [], []
    for a in data["answers"]:
        labels = a.get("labels")
        if not labels or any(v is None for v in labels):
            continue
        item = items[a["id"]]
        # The labels file keeps text and SQL only (query results stay out of Git), so the SQL is re-run on the
        # same snapshot to show the judge exactly what the owner saw.
        v = judge(item, {**a, **rubric_result(c, a.get("sql"), data["snapshot"])})
        if v["rubric_checks"] is None:
            disagreements.append({"key": a["key"], "error": v.get("judge_error")})
            continue
        labels = [bool(x) for x in labels]
        human += labels
        machine += v["rubric_checks"]
        item_h.append(all(labels))
        item_m.append(v["rubric_pass"])
        for n, (h, m) in enumerate(zip(labels, v["rubric_checks"]), 1):
            if h != m:
                disagreements.append({"key": a["key"], "check": n, "owner": h, "judge": m,
                                      "judge_reply": v["judge_reply"][-600:]})
        print(f"{a['key']}: owner {labels} judge {v['rubric_checks']}", flush=True)
    agree = lambda x, y: round(sum(p == q for p, q in zip(x, y)) / len(x), 3) if x else None  # noqa: E731
    return {"judge": judge.name, "answers": len(item_h), "checks": len(human),
            "check_agreement": agree(human, machine), "check_kappa": cohen_kappa(human, machine),
            "item_agreement": agree(item_h, item_m), "item_kappa": cohen_kappa(item_h, item_m),
            "owner_pass_rate": round(sum(item_h) / len(item_h), 3) if item_h else None,
            "judge_pass_rate": round(sum(item_m) / len(item_m), 3) if item_m else None,
            "disagreements": disagreements}


def score_runs(run_ids: list[str], log_mlflow: bool = False) -> None:
    """Judge the rubric items of finished runs (from `runs/<id>.jsonl`) and add the scores to their summaries."""
    from .run import RESULTS_DIR, RUNS_DIR, summarise

    items = {i.id: i for i in load()}
    judge = Judge()
    for run_id in run_ids:
        details_file, summary_file = RUNS_DIR / f"{run_id}.jsonl", RESULTS_DIR / f"{run_id}.json"
        details = [json.loads(line) for line in details_file.read_text(encoding="utf-8").splitlines() if line]
        for row in details:
            if not row["scored"] and items[row["id"]].rubric:
                row.update(judge(items[row["id"]], row))
        details_file.write_text("".join(json.dumps(d, default=str) + "\n" for d in details), encoding="utf-8")
        old = json.loads(summary_file.read_text())
        info = {"name": old["snapshot"], "source_versions": old["source_versions"]}
        summary = {**old, "rubric": summarise(run_id, old["candidate"], info, details, judge.name)["rubric"]}
        summary_file.write_text(json.dumps(summary, indent=1) + "\n")
        print(f"{run_id}: rubric {summary['rubric']['passed']}/{summary['rubric']['n']}, "
              f"failed {summary['rubric']['failed']}, judge errors {summary['rubric']['judge_errors']}", flush=True)
        if log_mlflow:
            from .mlflow_log import log_run
            log_run(summary, details_file)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["calibrate", "score"])
    p.add_argument("--labels", default=str(LABELS_FILE))
    p.add_argument("--runs", default="", help="score: comma-separated run ids")
    p.add_argument("--mlflow", action="store_true", help="score: log each scored run to MLflow")
    args = p.parse_args(argv)
    if args.action == "score":
        score_runs([r for r in args.runs.split(",") if r], args.mlflow)
        return 0
    report = calibrate(Path(args.labels))
    out = HERE / "labels" / f"calibration_{report['judge']}.json"
    out.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "disagreements"}, indent=1))
    print(f"{len(report['disagreements'])} disagreements, details in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
