"""Post-build check for the scheduled bronze and silver job (spark_python_task).

Fails the task when `title_reign` has more reigns ending `unrecorded` than allowed. Silver only
counts these gaps in its report (a new UFC vacancy the curated file does not cover yet), so without
this task a new gap would pass unnoticed. Read-only: it never writes a table.

    --schema=silver --max-unrecorded=0

Fix a failure by adding the vacancy to `silver/ufcal_silver/data/ufc_title_events.csv` and
redeploying the transform bundle, then rerun the job.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Sequence


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--catalog", default="mma")
    p.add_argument("--schema", default="silver")
    p.add_argument("--max-unrecorded", type=int, default=0,
                   help="fail when more reigns than this end 'unrecorded'")
    return p.parse_args(list(argv))


def evaluate(rows: list[dict[str, Any]], max_unrecorded: int) -> tuple[bool, str]:
    """Return (ok, message) for the reigns that end 'unrecorded'."""
    n = len(rows)
    if n <= max_unrecorded:
        return True, f"title_reign: {n} unrecorded reign end(s), allowed {max_unrecorded}: OK"
    lines = [f"title_reign: {n} unrecorded reign end(s), allowed {max_unrecorded}: FAIL",
             "Add the vacancy (or strip, promotion) to silver/ufcal_silver/data/ufc_title_events.csv:"]
    lines += [f"  {r}" for r in rows]
    return False, "\n".join(lines)


def main(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.getOrCreate()
    table = f"{args.catalog}.{args.schema}.title_reign"
    rows = [r.asDict() for r in spark.sql(f"SELECT * FROM {table} WHERE end_reason = 'unrecorded'").collect()]
    ok, message = evaluate(rows, args.max_unrecorded)
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    rc = main(sys.argv[1:])
    if rc:
        sys.exit(rc)  # non-zero fails the task, the job and (through the refresh task) the incremental run
