"""Baseline B0: Databricks AI/BI Genie, given the same knowledge as the single prompt.

    python -m evals.text2sql.candidates.genie create --snapshot eval_20261129     # once; saves genie_space.json
    python -m evals.text2sql.run --snapshot eval_20261129 --candidate evals.text2sql.candidates.genie:make

The space gets the snapshot tables, the "Notes on the data" and "Rules" sections of the single prompt as text
instructions, and the same 5 worked examples (with table names qualified), so the comparison is about the
system, not about what it was told. Each question starts a new conversation; the SQL Genie generated is then
run and scored by the harness like any other candidate.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import requests

from ..snapshot import SILVER_TABLES
from .single_prompt import PROMPTS

SPACE_FILE = Path(__file__).with_name("genie_space.json")
EXAMPLE = re.compile(r"Question: (.+?)\n```sql\n(.*?)```", re.S)


def _session() -> tuple[requests.Session, str]:
    host = os.environ["DATABRICKS_HOST"].strip().rstrip("/")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {os.environ['DATABRICKS_TOKEN']}"
    return s, host if host.startswith("http") else "https://" + host


def _section(text: str, title: str) -> str:
    m = re.search(rf"## {title}\n(.*?)(?=\n## |\Z)", text, re.S)
    return m.group(1).strip() if m else ""


def space_config(snapshot: str, prompt_version: str = "single_prompt_v1") -> dict[str, Any]:
    prompt = (PROMPTS / f"{prompt_version}.md").read_text(encoding="utf-8")
    instructions = (_section(prompt, "Notes on the data") + "\n\n" + _section(prompt, "Rules")).replace(
        "write table names without a catalog or schema prefix", "")
    ident = lambda: uuid.uuid4().hex  # noqa: E731
    examples = []
    for q, sql in EXAMPLE.findall(_section(prompt, "Examples")):
        qualified = re.sub(r"\b(FROM|JOIN)\s+(\w+)\b", lambda m: f"{m.group(1)} mma.{snapshot}.{m.group(2)}", sql)
        examples.append({"id": ident(), "question": [q.strip()], "sql": [qualified.strip()]})
    tables = [{"identifier": f"mma.{snapshot}.{t}"} for t in sorted(SILVER_TABLES) if t != "fighter_image"]
    return {"version": 2, "data_sources": {"tables": tables},
            "instructions": {"text_instructions": [{"id": ident(), "content": [instructions]}],
                             "example_question_sqls": sorted(examples, key=lambda e: e["id"])}}


def create(snapshot: str) -> dict[str, Any]:
    s, host = _session()
    body = {"warehouse_id": os.environ.get("DATABRICKS_WAREHOUSE_ID", "75ec5d6965a4af5e"),
            "title": f"MMA stats eval ({snapshot})", "description": "Text2SQL eval baseline B0; same knowledge as single_prompt_v1.",
            "serialized_space": json.dumps(space_config(snapshot))}
    r = s.post(f"{host}/api/2.0/genie/spaces", json=body, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"create space: HTTP {r.status_code}: {r.text[:400]}")
    info = {"space_id": r.json()["space_id"], "snapshot": snapshot}
    SPACE_FILE.write_text(json.dumps(info, indent=1) + "\n")
    return info


class Genie:
    def __init__(self, space_id: str | None = None, max_wait_s: int = 180) -> None:
        self.space_id = space_id or json.loads(SPACE_FILE.read_text())["space_id"]
        self.name = "genie__single_prompt_v1_knowledge"
        self.max_wait_s = max_wait_s
        self.s, self.host = _session()

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(6):
            r = self.s.post(f"{self.host}{path}", json=body, timeout=60)
            if r.status_code != 429:
                break
            time.sleep(15 * (attempt + 1))  # Genie's API is rate limited per workspace
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
        return r.json()

    def generate(self, question: str) -> dict[str, Any]:
        start = self._post(f"/api/2.0/genie/spaces/{self.space_id}/start-conversation", {"content": question})
        cid, mid = start["conversation_id"], start["message_id"]
        url = f"{self.host}/api/2.0/genie/spaces/{self.space_id}/conversations/{cid}/messages/{mid}"
        deadline = time.monotonic() + self.max_wait_s
        while True:
            msg = self.s.get(url, timeout=60).json()
            status = msg.get("status")
            if status in ("COMPLETED", "FAILED", "CANCELLED", "QUERY_RESULT_EXPIRED"):
                break
            if time.monotonic() > deadline:
                raise RuntimeError(f"Genie did not finish in {self.max_wait_s} s (status {status})")
            time.sleep(2)
        sql, text = None, []
        for a in msg.get("attachments") or []:
            if a.get("query", {}).get("query") and sql is None:
                sql = a["query"]["query"]
                if a["query"].get("description"):
                    text.append(a["query"]["description"])
            if a.get("text", {}).get("content"):
                text.append(a["text"]["content"])
        if status != "COMPLETED" and not text:
            text.append(f"Genie status {status}: {str(msg.get('error', ''))[:200]}")
        return {"sql": sql, "answer": "\n".join(text) or None}


def make() -> Genie:
    return Genie()


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["create"])
    p.add_argument("--snapshot", required=True)
    args = p.parse_args(argv)
    print(json.dumps(create(args.snapshot), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
