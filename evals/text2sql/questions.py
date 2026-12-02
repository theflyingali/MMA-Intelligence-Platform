"""Load and validate the eval set (`questions.yaml`)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .compare import AUTO_TYPES

QUESTIONS_FILE = Path(__file__).with_name("questions.yaml")
RUBRIC_TYPES = ("refusal", "refusal_or_unknown", "clarify_or_define", "multiple_definitions")
CATEGORIES = ("lookup", "aggregate", "ranking", "comparison", "time", "multi-hop", "judgement", "trap", "out-of-scope")


@dataclass(frozen=True)
class Item:
    id: str
    question: str
    category: str
    difficulty: str
    answer_type: str
    reference_sql: str | None
    answer_columns: tuple[Any, ...] | None
    source: str
    raw: dict[str, Any]

    @property
    def auto_scored(self) -> bool:
        return self.answer_type in AUTO_TYPES and self.reference_sql is not None

    @property
    def rubric(self) -> tuple[str, ...]:
        """Binary checks an LLM judge scores for items that cannot be scored by result (all must pass)."""
        return tuple(self.raw.get("rubric") or ())


def load(path: Path = QUESTIONS_FILE) -> list[Item]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    items, seen, problems = [], set(), []
    for q in data["questions"]:
        qid = q.get("id")
        if qid in seen:
            problems.append(f"{qid}: duplicate id")
        seen.add(qid)
        for key in ("question", "category", "difficulty", "answer_type"):
            if not q.get(key):
                problems.append(f"{qid}: missing {key}")
        if q.get("category") not in CATEGORIES:
            problems.append(f"{qid}: unknown category {q.get('category')!r}")
        if q.get("answer_type") not in AUTO_TYPES + RUBRIC_TYPES:
            problems.append(f"{qid}: unknown answer_type {q.get('answer_type')!r}")
        sql = q.get("reference_sql")
        if q.get("answer_type") in AUTO_TYPES and not sql:
            problems.append(f"{qid}: {q.get('answer_type')} needs reference_sql")
        if sql and sql.lstrip().split(None, 1)[0].upper() not in ("SELECT", "WITH"):
            problems.append(f"{qid}: reference_sql must be a SELECT")
        if q.get("answer_type") in RUBRIC_TYPES and not q.get("rubric"):
            problems.append(f"{qid}: {q.get('answer_type')} needs a rubric")
        cols = q.get("answer_columns")
        items.append(Item(qid, q.get("question", ""), q.get("category", ""), q.get("difficulty", ""),
                          q.get("answer_type", ""), sql, tuple(tuple(c) if isinstance(c, list) else c for c in cols) if cols else None, q.get("source", ""), q))
    if problems:
        raise ValueError("invalid eval set:\n  " + "\n  ".join(problems))
    return items
