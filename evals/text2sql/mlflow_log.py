"""Log eval runs to the workspace's managed MLflow, so candidates can be compared in the MLflow UI.

    python -m evals.text2sql.run --snapshot eval_20261129 --candidate <spec> --repeats 3 --judge --mlflow
    python -m evals.text2sql.mlflow_log backfill     # log the committed results/*.json that are not logged yet

One MLflow run per eval run, in the experiment `/Users/<you>/mma-text2sql-evals` (the user name is looked up
from the token, never stored). Logged: params (candidate, model, prompt version and hash, snapshot, eval set
hash, judge, git commit), metrics (execution accuracy overall and per category, valid SQL rate, rubric
accuracy, tokens, latency), the summary JSON and a per-question table (SQL, verdict, reason; no query results,
which stay out of Git and MLflow). The committed `results/*.json` remain the source of truth for `report.py`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import requests

HERE = Path(__file__).parent
EXPERIMENT = "mma-text2sql-evals"
TABLE_FIELDS = ("id", "category", "difficulty", "answer_type", "correct", "rubric_pass", "reason", "sql", "answer", "draft",
                "generate_s")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.exists() else ""


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def experiment_name() -> str:
    host = os.environ["DATABRICKS_HOST"].strip().rstrip("/")
    host = host if host.startswith("http") else "https://" + host
    r = requests.get(f"{host}/api/2.0/preview/scim/v2/Me", timeout=30,
                     headers={"Authorization": f"Bearer {os.environ['DATABRICKS_TOKEN']}"})
    r.raise_for_status()
    return f"/Users/{r.json()['userName']}/{EXPERIMENT}"


def _setup() -> Any:
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    mlflow.set_tracking_uri("databricks")
    mlflow.set_experiment(experiment_name())
    return mlflow


def params_for(summary: dict[str, Any]) -> dict[str, str]:
    """Candidate names are `<prompt version>__<model>` (or `reference`, `genie__<knowledge>`)."""
    cand = summary["candidate"]
    prompt, _, model = cand.partition("__")
    if prompt == "genie":
        prompt, model = model, "genie"
    return {"candidate": cand, "model": model or cand, "prompt_version": prompt, "prompt_sha": "+".join(_sha(HERE / "candidates" / "prompts" / f"{p}.md") for p in prompt.split("+")),
            "snapshot": summary["snapshot"], "questions_file": summary.get("questions_file", ""),
            "judge": (summary.get("rubric") or {}).get("judge", "none")}


def metrics_for(summary: dict[str, Any]) -> dict[str, float]:
    m: dict[str, float] = {"execution_accuracy": summary["execution_accuracy"]["accuracy"],
                           "correct": summary["execution_accuracy"]["correct"],
                           "valid_sql_rate": summary["valid_sql_rate"] or 0.0,
                           "prompt_tokens": summary.get("tokens", {}).get("prompt", 0),
                           "completion_tokens": summary.get("tokens", {}).get("completion", 0)}
    for key in ("generate_seconds_p50", "generate_seconds_p95"):
        if summary.get(key) is not None:
            m[key] = summary[key]
    for group in ("by_category", "by_difficulty"):
        for k, v in summary.get(group, {}).items():
            if v.get("accuracy") is not None:
                m[f"{group.removeprefix('by_')}.{k}"] = v["accuracy"]
    rubric = summary.get("rubric") or {}
    if rubric.get("accuracy") is not None:
        m["rubric_accuracy"] = rubric["accuracy"]
        scored, judged = summary["execution_accuracy"], rubric
        m["overall_accuracy"] = round((scored["correct"] + judged["passed"]) / (scored["n"] + judged["n"]), 3)
    return m


def log_run(summary: dict[str, Any], details_file: Path | None = None, cand: Any = None, backfilled: bool = False) -> str:
    mlflow = _setup()
    with mlflow.start_run(run_name=summary["run_id"]) as r:
        params = params_for(summary)
        params["git_commit"] = _git_commit()
        params["questions_sha"] = summary.get("questions_sha") or "unknown"
        if backfilled:  # logged after the fact: the commit and eval set it ran on are not recorded in the summary
            params["git_commit"] = params["questions_sha"] = "unknown (backfill)"
        mlflow.log_params(params)
        mlflow.set_tags({"phase": "3", "harness": "evals.text2sql", "source_versions": json.dumps(summary["source_versions"])})
        mlflow.log_metrics(metrics_for(summary))
        mlflow.log_dict(summary, "summary.json")
        if details_file and details_file.exists():
            rows = [json.loads(line) for line in details_file.read_text(encoding="utf-8").splitlines() if line]
            mlflow.log_table({f: [str(d.get(f)) for d in rows] for f in TABLE_FIELDS}, "items.json")
        if cand is not None and getattr(cand, "system", None):
            mlflow.log_text(cand.system, "prompt.md")
        return r.info.run_id


def backfill() -> list[str]:
    mlflow = _setup()
    logged = {r for r in mlflow.search_runs(output_format="list", max_results=1000) for r in [r.info.run_name]}
    done = []
    for path in sorted((HERE / "results").glob("*.json")):
        summary = json.loads(path.read_text())
        if summary["run_id"] in logged:
            continue
        log_run(summary, HERE / "runs" / f"{summary['run_id']}.jsonl", backfilled=True)
        done.append(summary["run_id"])
        print(f"logged {summary['run_id']}", flush=True)
    return done


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["backfill"])
    p.parse_args(argv)
    print(f"{len(backfill())} runs logged")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
