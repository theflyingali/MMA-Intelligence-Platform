"""Pin the data an eval run sees: shallow clones of the silver tables in their own schema.

    python -m evals.text2sql.snapshot create            # mma.eval_<today>, from mma.silver
    python -m evals.text2sql.snapshot create --name eval_20261129

A shallow clone copies only Delta metadata, so it is quick and nearly free, and it keeps answering with the
same data while silver moves on. The silver table versions it was cloned from are written to
`snapshots/<name>.json` (committed), so every run can say exactly which data it used. Needs the owner's
credentials (it creates a schema); eval runs then only read from it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

SNAPSHOT_DIR = Path(__file__).with_name("snapshots")
SILVER_TABLES = ("event", "bout", "fighter_bout", "round_stats", "odds", "fighter", "fighter_record",
                 "fighter_image", "title_reign")


def client(schema: str = "silver") -> Any:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from app.db import Settings, SqlClient

    values = {**os.environ, "DATABRICKS_WAREHOUSE_ID": os.environ.get("DATABRICKS_WAREHOUSE_ID", "75ec5d6965a4af5e")}
    settings = Settings.from_mapping(values)
    return SqlClient(Settings(**{**settings.__dict__, "schema": schema}))


def execute(c: Any, sql: str) -> list[list[Any]]:
    """Any statement (DDL included), through the same authenticated client the queries use."""
    r = c._call("POST", "/api/2.0/sql/statements",
                json={"warehouse_id": c.settings.warehouse_id, "statement": sql, "wait_timeout": "50s"})
    state = r.get("status", {}).get("state")
    if state != "SUCCEEDED":
        raise RuntimeError(f"{state}: {r.get('status', {}).get('error', {}).get('message', '')[:300]} ({sql[:80]})")
    return r.get("result", {}).get("data_array") or []


def create(name: str, catalog: str = "mma", source: str = "silver") -> dict[str, Any]:
    if not name.startswith("eval_"):
        raise ValueError("snapshot names start with eval_ (they are dropped and recreated freely)")
    c = client()
    execute(c, f"CREATE SCHEMA IF NOT EXISTS {catalog}.{name} COMMENT 'Text2SQL eval snapshot of {catalog}.{source}'")
    tables = {}
    for t in SILVER_TABLES:
        version = int(execute(c, f"DESCRIBE HISTORY {catalog}.{source}.{t} LIMIT 1")[0][0])
        execute(c, f"CREATE OR REPLACE TABLE {catalog}.{name}.{t} SHALLOW CLONE {catalog}.{source}.{t} VERSION AS OF {version}")
        tables[t] = version
    info = {"name": name, "catalog": catalog, "source_schema": source, "source_versions": tables,
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    (SNAPSHOT_DIR / f"{name}.json").write_text(json.dumps(info, indent=1) + "\n")
    return info


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["create"])
    p.add_argument("--name", default=f"eval_{date.today():%Y%m%d}")
    args = p.parse_args(argv)
    print(json.dumps(create(args.name), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
