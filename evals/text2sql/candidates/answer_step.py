"""Candidate: SQL from the single prompt, then an answer step that sees the result before replying.

    python -m evals.text2sql.run --snapshot eval_20261129 --candidate evals.text2sql.candidates.answer_step:gpt_oss_120b \
        --repeats 3 --judge --mlflow

Step 1 is unchanged (`single_prompt_v3`), so execution accuracy should stay where v3 is and any change shows up
in the rubric items: with v3 the model explains its reading before it sees the result, so it cannot say "they
never fought", "no date of birth in the data" or which other definitions exist. Step 2 gets the question, step
1's note, the SQL and the first rows of the result (or the error) and writes the reply. Refusals (no SQL) skip
step 2. The harness runs the SQL through its own read-only executor (`bind_executor`), the same guard and the
same snapshot as scoring, and reuses the result for scoring.
"""

from __future__ import annotations

from typing import Any, Callable

import pandas as pd

from .single_prompt import PROMPTS, SinglePrompt

HEAD_ROWS = 20
Executor = Callable[[str], tuple[pd.DataFrame | None, str | None]]


def result_text(df: pd.DataFrame | None, error: str | None, head_rows: int = HEAD_ROWS) -> str:
    if df is None:
        return f"The query failed: {error or 'unknown error'}"
    if df.empty:
        return "The query returned no rows."
    head = df.head(head_rows)
    lines = [" | ".join(map(str, head.columns))]
    lines += [" | ".join("null" if pd.isna(v) else str(v)[:80] for v in row) for row in head.itertuples(index=False)]
    more = f" (first {head_rows} shown)" if len(df) > head_rows else ""
    return f"{len(df)} rows{more}:\n" + "\n".join(lines)


class AnswerStep:
    def __init__(self, endpoint: str, sql_prompt: str = "single_prompt_v3", answer_prompt: str = "answer_v1") -> None:
        self.sql_step = SinglePrompt(endpoint, prompt_version=sql_prompt)
        self.answer_system = (PROMPTS / f"{answer_prompt}.md").read_text(encoding="utf-8")
        self.name = f"{sql_prompt}+{answer_prompt}__{endpoint}"
        self.system = self.sql_step.system + "\n\n---\n\n" + self.answer_system  # logged to MLflow as prompt.md
        self.execute: Executor | None = None

    def bind_executor(self, execute: Executor) -> None:
        self.execute = execute

    def generate(self, question: str) -> dict[str, Any]:
        out = self.sql_step.generate(question)
        if not out.get("sql"):
            return out
        if self.execute is None:
            raise RuntimeError("AnswerStep needs an executor: run it through evals.text2sql.run")
        df, error = self.execute(out["sql"])
        user = (f"Question: {question}\n\nHow the query step read it: {out.get('answer') or '(no note)'}\n\n"
                f"SQL:\n{out['sql']}\n\nResult: {result_text(df, error)}")
        reply, usage = self.sql_step.chat([{"role": "system", "content": self.answer_system},
                                           {"role": "user", "content": user}])
        total = {k: int((out.get("usage") or {}).get(k, 0) or 0) + int(usage.get(k, 0) or 0)
                 for k in ("prompt_tokens", "completion_tokens")}
        return {"sql": out["sql"], "answer": reply.strip() or out.get("answer"), "draft": out.get("answer"),
                "usage": total}


def gpt_oss_120b() -> AnswerStep:
    return AnswerStep("databricks-gpt-oss-120b")


make = gpt_oss_120b
