"""Run read-only checks (or any SQL) on the SQL warehouse from the command line.

    python scripts/run_sql.py "SHOW SCHEMAS IN mma" "SELECT count(*) FROM mma.silver.bout"

Each argument is one statement; rows print as lists. Uses the first SQL warehouse unless --warehouse-id
is given. Credentials come from DATABRICKS_HOST and DATABRICKS_TOKEN (or DATABRICKS_CONFIG_PROFILE) and
are never printed. The warehouse is a single 2X-Small on Free Edition, so keep queries small.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any


def rows_of(result: Any) -> list[list[Any]]:
    """Rows of a statement result; DDL statements (DROP, CREATE) return no rows at all."""
    if result is None:
        return []
    return list(result.data_array or [])


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("statements", nargs="+")
    p.add_argument("--warehouse-id", default=None)
    args = p.parse_args(argv)

    from databricks.sdk import WorkspaceClient
    from databricks.sdk.service.sql import StatementState

    w = WorkspaceClient()
    warehouse = args.warehouse_id or next(iter(w.warehouses.list())).id
    status = 0
    for sql in args.statements:
        print(">>", " ".join(sql.split())[:120])
        r = w.statement_execution.execute_statement(statement=sql, warehouse_id=warehouse, wait_timeout="50s")
        while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
            r = w.statement_execution.get_statement(r.statement_id)
        if r.status.state != StatementState.SUCCEEDED:
            print("   ERROR:", r.status.error)
            status = 1
            continue
        for row in rows_of(r.result):
            print("  ", row)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
