"""Compare candidates across the committed run summaries in `results/`.

    python -m evals.text2sql.report                     # all candidates on the latest snapshot
    python -m evals.text2sql.report --snapshot eval_20261129
    python -m evals.text2sql.report --questions-sha any  # include runs on older versions of the eval set

Models are not deterministic even at temperature 0, so each candidate should be run several times; the report
gives the mean, the range and the per-category mean, and which items fail in every run (stable failures are
the ones worth fixing first).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

RESULTS = Path(__file__).with_name("results")
QUESTIONS = Path(__file__).with_name("questions.yaml")


def current_questions_sha(questions_file: Path = QUESTIONS) -> str:
    return hashlib.sha256(questions_file.read_bytes()).hexdigest()[:12]


def load(snapshot: str | None, questions_sha: str | None = None) -> dict[str, list[dict]]:
    """Runs on one snapshot and one version of the eval set (by default the current file): runs scored against
    an older reference SQL are not comparable. Runs from before the hash was recorded have none."""
    runs = [json.loads(p.read_text()) for p in sorted(RESULTS.glob("*.json"))]
    if snapshot is None and runs:
        snapshot = sorted(r["snapshot"] for r in runs)[-1]
    by: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        if r["snapshot"] == snapshot and (questions_sha == "any" or r.get("questions_sha") == questions_sha):
            by[r["candidate"]].append(r)
    return by


def table(by: dict[str, list[dict]]) -> str:
    lines = ["| Candidate | Runs | Accuracy, mean (range) | Valid SQL | Rubric, mean | Always fails |",
             "|---|---|---|---|---|---|"]
    cats: dict[str, dict[str, float]] = {}
    for cand, runs in sorted(by.items(), key=lambda kv: -sum(r["execution_accuracy"]["accuracy"] for r in kv[1]) / len(kv[1])):
        accs = [r["execution_accuracy"]["accuracy"] for r in runs]
        n = runs[0]["execution_accuracy"]["n"]
        always = sorted(set.intersection(*(set(r["failed"]) for r in runs)))
        valid = sum(r["valid_sql_rate"] for r in runs) / len(runs)
        rub = [r["rubric"]["accuracy"] for r in runs if (r.get("rubric") or {}).get("accuracy") is not None]
        rubric = f"{sum(rub) / len(rub):.1%} ({len(rub)} runs)" if rub else "not judged"
        lines.append(f"| {cand} | {len(runs)} | {sum(accs) / len(accs):.1%} ({min(accs):.1%} to {max(accs):.1%}) of {n} "
                     f"| {valid:.1%} | {rubric} | {', '.join(always) or 'none'} |")
        cats[cand] = {c: sum(r["by_category"].get(c, {}).get("accuracy") or 0 for r in runs) / len(runs)
                      for c in runs[0]["by_category"]}
    names = sorted({c for v in cats.values() for c in v})
    lines += ["", "| Candidate | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
    for cand, v in cats.items():
        lines.append(f"| {cand} | " + " | ".join(f"{v.get(c, 0):.0%}" for c in names) + " |")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--snapshot", default=None)
    p.add_argument("--questions", default=QUESTIONS.name, help="eval set file, e.g. questions_holdout.yaml")
    p.add_argument("--questions-sha", default=None, help="eval set version (default: the current file; 'any' for all)")
    args = p.parse_args(argv)
    sha = args.questions_sha or current_questions_sha(QUESTIONS.with_name(args.questions))
    print(f"Eval set {args.questions} {sha}\n")
    print(table(load(args.snapshot, sha)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
