"""Compare a candidate's query result with the reference result, by value.

Text2SQL answers are judged on what they return, not on column names or SQL text. Each eval item names the
reference columns that carry the answer (`answer_columns`, default: the first column). A candidate row
"contains" a reference row when every answer value appears somewhere in the candidate row:
- numbers match within 0.5% (and 0.73 matches 73, a share written as a percentage);
- text matches without case or accents ("José Aldo" = "jose aldo");
- dates and timestamps match on the calendar date.

How rows are compared depends on `answer_type`:
- `number` and `row`: the first reference row must be contained in the first candidate row;
- `ordered_list`: the top reference row must be contained in the top candidate row (top-1). `top3_in_order`
  is reported as a secondary metric;
- `list`: the same set of rows, in any order (each side contains the other); an empty reference means the
  candidate must return no rows.
Other answer types (refusal, clarify_or_define, multiple_definitions, refusal_or_unknown) need a rubric and are
not scored here.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Sequence

import pandas as pd

AUTO_TYPES = ("number", "row", "ordered_list", "list")
REL_TOL = 0.005


@dataclass(frozen=True)
class Score:
    scored: bool  # False when the item needs a rubric
    correct: bool | None
    reason: str
    top3_in_order: bool | None = None


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return None if isinstance(v, float) and math.isnan(v) else float(v)
    try:
        return float(str(v).replace(",", "").rstrip("%"))
    except ValueError:
        return None


def _text(v: Any) -> str:
    s = unicodedata.normalize("NFKD", str(v))
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).casefold().split())


def _missing(v: Any) -> bool:
    try:
        return v is None or bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def values_match(ref: Any, cand: Any) -> bool:
    if _missing(ref) or _missing(cand):
        return _missing(ref) and _missing(cand)
    if isinstance(ref, (datetime, date, pd.Timestamp)) or isinstance(cand, (datetime, date, pd.Timestamp)):
        try:
            return pd.Timestamp(ref).date() == pd.Timestamp(cand).date()
        except (ValueError, TypeError):
            return False
    a, b = _number(ref), _number(cand)
    if a is not None and b is not None:
        for x in (b, b / 100, b * 100):
            if math.isclose(a, x, rel_tol=REL_TOL, abs_tol=1e-9):
                return True
        return False
    return _text(ref) == _text(cand)


def row_contains(cand_row: Sequence[Any], ref_values: Sequence[Any]) -> bool:
    """Every reference value is found in a different cell of the candidate row."""
    free = list(cand_row)
    for rv in ref_values:
        for i, cv in enumerate(free):
            if values_match(rv, cv):
                free.pop(i)
                break
        else:
            return False
    return True


def _rows(df: pd.DataFrame, columns: Sequence[str] | None = None) -> list[list[Any]]:
    sub = df[list(columns)] if columns else df
    return [list(r) for r in sub.itertuples(index=False, name=None)]


def score(answer_type: str, reference: pd.DataFrame, candidate: pd.DataFrame | None,
          answer_columns: Sequence[Any] | None = None) -> Score:
    """Score one item. `answer_columns` is a list of column names, or a list of alternative lists
    (e.g. [["height_cm"], ["height_in"]]): the candidate passes if any alternative matches."""
    if answer_columns and not isinstance(answer_columns[0], str):
        results = [score(answer_type, reference, candidate, alt) for alt in answer_columns]
        return next((r for r in results if r.correct), results[0])
    if answer_type not in AUTO_TYPES:
        return Score(False, None, "needs a rubric")
    if candidate is None:
        return Score(True, False, "no result (no SQL, or the SQL failed)")
    cols = list(answer_columns or reference.columns[:1])
    missing_cols = [c for c in cols if c not in reference.columns]
    if missing_cols:
        raise ValueError(f"answer_columns not in the reference result: {missing_cols}")
    ref, cand = _rows(reference, cols), _rows(candidate)

    if answer_type == "list":
        if not ref:
            return Score(True, not cand, "expected no rows" if cand else "no rows, as expected")
        ok = all(any(row_contains(c, r) for c in cand) for r in ref) and len(cand) == len(ref)
        return Score(True, ok, "same set" if ok else f"set differs ({len(cand)} rows vs {len(ref)})")
    if not ref:
        raise ValueError("reference result is empty for an item that expects a value")
    if not cand:
        return Score(True, False, "candidate returned no rows")
    top = row_contains(cand[0], ref[0])
    top3 = None
    if answer_type == "ordered_list":
        k = min(3, len(ref))
        top3 = len(cand) >= k and all(row_contains(cand[i], ref[i]) for i in range(k))
    return Score(True, top, "top answer matches" if top else f"top answer differs: {cand[0][:4]} vs {ref[0]}", top3)
