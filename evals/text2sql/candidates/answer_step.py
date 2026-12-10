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

from .single_prompt import PROMPTS, SinglePrompt, parse

HEAD_ROWS = 20
REPAIR_MESSAGE = ("The query failed with this error:\n{error}\n\nWrite one corrected query in a ```sql code block, "
                  "then one sentence on how you read the question. If the question cannot be answered with this data, "
                  "reply NO_SQL: with a short explanation.")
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
    def __init__(self, endpoint: str, sql_prompt: str = "single_prompt_v3", answer_prompt: str = "answer_v1",
                 repairs: int = 0) -> None:
        self.sql_step = SinglePrompt(endpoint, prompt_version=sql_prompt)
        self.answer_system = (PROMPTS / f"{answer_prompt}.md").read_text(encoding="utf-8")
        self.repairs = repairs
        self.name = f"{sql_prompt}+{f'repair{repairs}+' if repairs else ''}{answer_prompt}__{endpoint}"
        self.system = self.sql_step.system + "\n\n---\n\n" + self.answer_system  # logged to MLflow as prompt.md
        self.execute: Executor | None = None

    def bind_executor(self, execute: Executor) -> None:
        self.execute = execute

    def generate(self, question: str) -> dict[str, Any]:
        messages = [{"role": "system", "content": self.sql_step.system},
                    {"role": "user", "content": f"Question: {question}"}]
        reply, usage = self.sql_step.chat(messages)
        out = {**parse(reply), "usage": usage}
        if not out.get("sql"):
            return out
        if self.execute is None:
            raise RuntimeError("AnswerStep needs an executor: run it through evals.text2sql.run")
        df, error = self.execute(out["sql"])
        # Error repair: a failed query goes back to the SQL model with the error, up to `repairs` times.
        # Empty results are not errors (they can be the right answer), so they are never repaired.
        repaired = []
        while error and len(repaired) < self.repairs:
            repaired.append(error[:300])
            messages += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": REPAIR_MESSAGE.format(error=error[:1000])}]
            reply, more = self.sql_step.chat(messages)
            usage = {k: int(usage.get(k, 0) or 0) + int(more.get(k, 0) or 0) for k in ("prompt_tokens", "completion_tokens")}
            fixed = parse(reply)
            if not fixed.get("sql"):
                return {**fixed, "usage": usage, "repairs": repaired}
            out = {**fixed, "usage": usage}
            df, error = self.execute(out["sql"])
        user = (f"Question: {question}\n\nHow the query step read it: {out.get('answer') or '(no note)'}\n\n"
                f"SQL:\n{out['sql']}\n\nResult: {result_text(df, error)}")
        reply, usage = self.sql_step.chat([{"role": "system", "content": self.answer_system},
                                           {"role": "user", "content": user}])
        total = {k: int((out.get("usage") or {}).get(k, 0) or 0) + int(usage.get(k, 0) or 0)
                 for k in ("prompt_tokens", "completion_tokens")}
        result = {"sql": out["sql"], "answer": reply.strip() or out.get("answer"), "draft": out.get("answer"),
                  "usage": total}
        if repaired:
            result["repairs"] = repaired
        return result


def gpt_oss_120b() -> AnswerStep:
    return AnswerStep("databricks-gpt-oss-120b")


def gpt_oss_120b_v4() -> AnswerStep:
    """v4 glossary (owner rules: 30 takedown attempts, durations in minutes), no repair: the new baseline."""
    return AnswerStep("databricks-gpt-oss-120b", sql_prompt="single_prompt_v4")


def gpt_oss_120b_v4_repair() -> AnswerStep:
    """As gpt_oss_120b_v4, plus one error-repair retry when the SQL fails."""
    return AnswerStep("databricks-gpt-oss-120b", sql_prompt="single_prompt_v4", repairs=1)


make = gpt_oss_120b
