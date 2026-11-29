"""Compare candidates across the committed run summaries in `results/`.

    python -m evals.text2sql.report                     # all candidates on the latest snapshot
    python -m evals.text2sql.report --snapshot eval_20261129

Models are not deterministic even at temperature 0, so each candidate should be run several times; the report
gives the mean, the range and the per-category mean, and which items fail in every run (stable failures are
the ones worth fixing first).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

RESULTS = Path(__file__).with_name("results")


def load(snapshot: str | None) -> dict[str, list[dict]]:
    runs = [json.loads(p.read_text()) for p in sorted(RESULTS.glob("*.json"))]
    if snapshot is None and runs:
        snapshot = sorted(r["snapshot"] for r in runs)[-1]
    by: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        if r["snapshot"] == snapshot:
            by[r["candidate"]].append(r)
    return by


def table(by: dict[str, list[dict]]) -> str:
    lines = ["| Candidate | Runs | Accuracy, mean (range) | Valid SQL | Always fails |", "|---|---|---|---|---|"]
    cats: dict[str, dict[str, float]] = {}
    for cand, runs in sorted(by.items(), key=lambda kv: -sum(r["execution_accuracy"]["accuracy"] for r in kv[1]) / len(kv[1])):
        accs = [r["execution_accuracy"]["accuracy"] for r in runs]
        n = runs[0]["execution_accuracy"]["n"]
        always = sorted(set.intersection(*(set(r["failed"]) for r in runs)))
        valid = sum(r["valid_sql_rate"] for r in runs) / len(runs)
        lines.append(f"| {cand} | {len(runs)} | {sum(accs) / len(accs):.1%} ({min(accs):.1%} to {max(accs):.1%}) of {n} "
                     f"| {valid:.1%} | {', '.join(always) or 'none'} |")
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
    args = p.parse_args(argv)
    print(table(load(args.snapshot)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
