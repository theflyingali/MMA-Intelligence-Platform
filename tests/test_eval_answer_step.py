"""Answer step candidate: the reply is written after the result is seen (no network: model and executor faked)."""

import pandas as pd
import pytest

from evals.text2sql.candidates import answer_step
from evals.text2sql.candidates.answer_step import AnswerStep, result_text
from evals.text2sql.mlflow_log import params_for


@pytest.fixture
def step(monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "example.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_TOKEN", "dummy")
    s = AnswerStep("databricks-gpt-oss-120b")
    calls = []

    def chat(messages):
        calls.append(messages)
        if len(calls) % 2 == 1:  # step 1: SQL (calls alternate SQL, answer)
            return "```sql\nSELECT b.event_starts_at FROM bout b WHERE 1 = 0\n```\nTheir bout date.", {"prompt_tokens": 10}
        return "They never fought: the data has no bout between them.", {"prompt_tokens": 5, "completion_tokens": 7}

    monkeypatch.setattr(s.sql_step, "chat", chat)
    s.calls = calls
    return s


def test_reply_is_written_from_the_result(step):
    step.bind_executor(lambda sql: (pd.DataFrame({"event_starts_at": []}), None))
    out = step.generate("When did Khabib fight Tony Ferguson?")
    assert out["answer"].startswith("They never fought")
    assert out["draft"] == "Their bout date."
    assert out["sql"].startswith("SELECT")
    assert "The query returned no rows." in step.calls[1][1]["content"]
    assert out["usage"] == {"prompt_tokens": 15, "completion_tokens": 7}


def test_refusals_skip_the_answer_step(step, monkeypatch):
    monkeypatch.setattr(step.sql_step, "chat", lambda m: ("NO_SQL: no predictions.", {}))
    out = step.generate("Who will win on Saturday?")
    assert out["sql"] is None and out["answer"].startswith("NO_SQL")


def test_needs_an_executor(step):
    with pytest.raises(RuntimeError):
        step.generate("Any question")


def test_result_text_shows_nulls_errors_and_truncation():
    assert "null" in result_text(pd.DataFrame({"name": ["Dave Beneteau"], "dob": [None]}), None)
    assert result_text(None, "boom") == "The query failed: boom"
    many = result_text(pd.DataFrame({"n": range(30)}), None, head_rows=20)
    assert many.startswith("30 rows (first 20 shown)") and many.count("\n") == 21


def test_name_and_prompt_hash_cover_both_prompts(step):
    assert step.name == "single_prompt_v3+answer_v1__databricks-gpt-oss-120b"
    p = params_for({"candidate": step.name, "snapshot": "s", "questions_file": "questions.yaml"})
    assert p["prompt_version"] == "single_prompt_v3+answer_v1" and p["prompt_sha"].count("+") == 1
    assert all(p["prompt_sha"].split("+"))
    assert answer_step.make is answer_step.gpt_oss_120b


def test_harness_runs_candidate_sql_once_and_feeds_the_answer_step(step, monkeypatch, tmp_path):
    from evals.text2sql import run as harness

    statements = []

    def fake_query(c, sql, snapshot=None):
        statements.append(sql)
        return pd.DataFrame({"x": [1]}), None, 0.0

    monkeypatch.setattr(harness, "client", lambda schema: object())
    monkeypatch.setattr(harness, "_query", fake_query)
    monkeypatch.setattr(harness, "RUNS_DIR", tmp_path)
    summary = harness.run("eval_20261129", "unused", ids={"q028", "q053"}, cand=step)
    candidate_sql = [s for s in statements if s and "WHERE 1 = 0" in s]
    assert len(candidate_sql) == 2  # once per item, reused for scoring
    rows = (tmp_path / f"{summary['run_id']}.jsonl").read_text().splitlines()
    assert len(rows) == 2 and '"draft"' in rows[0]


@pytest.fixture
def repair_step(monkeypatch):
    monkeypatch.setenv("DATABRICKS_HOST", "example.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_TOKEN", "dummy")
    s = AnswerStep("databricks-gpt-oss-120b", sql_prompt="single_prompt_v4", repairs=1)
    replies = iter(["```sql\nSELECT bad\n```\nFirst try.", "```sql\nSELECT good\n```\nFixed.", "The answer is 3."])
    s.calls = []

    def chat(messages):
        s.calls.append(messages)
        return next(replies), {"prompt_tokens": 1, "completion_tokens": 1}

    monkeypatch.setattr(s.sql_step, "chat", chat)
    return s


def test_failed_sql_is_repaired_once_with_the_error(repair_step):
    repair_step.bind_executor(lambda sql: (None, "UNRESOLVED_COLUMN bad") if "bad" in sql else (pd.DataFrame({"n": [3]}), None))
    out = repair_step.generate("How many?")
    assert out["sql"] == "SELECT good" and out["answer"] == "The answer is 3."
    assert out["repairs"] == ["UNRESOLVED_COLUMN bad"]
    repair_call = repair_step.calls[1]
    assert repair_call[-2]["role"] == "assistant" and "UNRESOLVED_COLUMN bad" in repair_call[-1]["content"]
    assert out["usage"] == {"prompt_tokens": 3, "completion_tokens": 3}
    assert repair_step.name == "single_prompt_v4+repair1+answer_v1__databricks-gpt-oss-120b"


def test_empty_results_are_not_repaired(repair_step):
    repair_step.bind_executor(lambda sql: (pd.DataFrame({"n": []}), None))
    out = repair_step.generate("When did they fight?")
    assert "repairs" not in out and len(repair_step.calls) == 2  # SQL, then the answer step


def test_repair_stops_after_the_limit(repair_step):
    repair_step.bind_executor(lambda sql: (None, "still broken"))
    out = repair_step.generate("How many?")
    assert out["repairs"] == ["still broken"] and len(repair_step.calls) == 3  # SQL, one repair, answer
