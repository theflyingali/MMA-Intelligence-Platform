"""Baseline B1: one model call with the schema, the data rules and 5 examples; one SQL query back.

    python -m evals.text2sql.run --snapshot eval_20261129 --candidate evals.text2sql.candidates.single_prompt:gpt_oss_120b
    python -m evals.text2sql.run --snapshot eval_20261129 --candidate evals.text2sql.candidates.single_prompt:llama_70b

Calls a Databricks Foundation Model API endpoint (pay-per-token) with temperature 0. The prompt is versioned
in `prompts/`; the run summary records the candidate name, which includes the prompt version and model.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

import requests

PROMPTS = Path(__file__).with_name("prompts")
SQL_BLOCK = re.compile(r"```sql\s*(.*?)```", re.S | re.I)


def parse(reply: str) -> dict[str, Any]:
    """SQL from the first ```sql block, or none when the model declines with NO_SQL."""
    m = SQL_BLOCK.search(reply)
    if m and m.group(1).strip():
        sql = m.group(1).strip().rstrip(";").strip()
        return {"sql": sql, "answer": SQL_BLOCK.sub("", reply).strip() or None}
    return {"sql": None, "answer": reply.strip()}


def _text(message: dict[str, Any]) -> str:
    """Chat content may be a string or a list of parts (reasoning models return reasoning and text parts)."""
    content = message.get("content")
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") for p in content or [] if isinstance(p, dict) and p.get("type") == "text")


class SinglePrompt:
    def __init__(self, endpoint: str, prompt_version: str = "single_prompt_v1", max_tokens: int = 4000) -> None:
        self.endpoint = endpoint
        self.system = (PROMPTS / f"{prompt_version}.md").read_text(encoding="utf-8")
        self.name = f"{prompt_version}__{endpoint}"
        self.max_tokens = max_tokens
        host = os.environ["DATABRICKS_HOST"].strip().rstrip("/")
        self.url = f"{host if host.startswith('http') else 'https://' + host}/serving-endpoints/{endpoint}/invocations"
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {os.environ['DATABRICKS_TOKEN']}"
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}

    def chat(self, messages: list[dict[str, str]]) -> tuple[str, dict[str, Any]]:
        """One call at temperature 0, retrying on rate limits; returns the reply text and token usage."""
        body = {"messages": messages, "temperature": 0, "max_tokens": self.max_tokens}
        for attempt in range(4):
            r = self.session.post(self.url, json=body, timeout=120)
            if r.status_code not in (429, 503):
                break
            time.sleep(10 * (attempt + 1))
        if r.status_code != 200:
            raise RuntimeError(f"{self.endpoint} returned HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        for k in self.usage:
            self.usage[k] += int(data.get("usage", {}).get(k, 0) or 0)
        return _text(data["choices"][0]["message"]), data.get("usage") or {}

    def generate(self, question: str) -> dict[str, Any]:
        text, usage = self.chat([{"role": "system", "content": self.system},
                                 {"role": "user", "content": f"Question: {question}"}])
        out = parse(text)
        out["usage"] = usage
        return out


def gpt_oss_120b() -> SinglePrompt:
    return SinglePrompt("databricks-gpt-oss-120b")


def llama_70b() -> SinglePrompt:
    return SinglePrompt("databricks-meta-llama-3-3-70b-instruct")


make = gpt_oss_120b


def gpt_oss_120b_v2() -> SinglePrompt:
    """v1 plus a definitions glossary (minimum samples, no contests, "current", title fights, corners)."""
    return SinglePrompt("databricks-gpt-oss-120b", prompt_version="single_prompt_v2")


def gpt_oss_120b_v3() -> SinglePrompt:
    """v2 with the glossary refined: minimums for rates only, takedown shares only from round stats,
    "currently" covers streaks, win rates over decided bouts."""
    return SinglePrompt("databricks-gpt-oss-120b", prompt_version="single_prompt_v3")
