"""Judge parsing, agreement statistics, the write guard and MLflow metric mapping (no network)."""

import pytest

from evals.text2sql.judge import build_messages, cohen_kappa, parse_verdict, render_response
from evals.text2sql.mlflow_log import metrics_for, params_for
from evals.text2sql.questions import load
from evals.text2sql.run import FORBIDDEN, WRITES


def test_every_rubric_item_has_checks():
    items = [i for i in load() if not i.auto_scored]
    assert len(items) == 11
    assert all(2 <= len(i.rubric) <= 4 for i in items)


def test_parse_verdict_orders_checks_and_ignores_surrounding_text():
    reply = 'Sure: {"checks": [{"check": 2, "reason": "x", "pass": false}, {"check": 1, "reason": "y", "pass": true}]}'
    assert parse_verdict(reply, 2) == [True, False]


@pytest.mark.parametrize("reply", ["no json here", '{"checks": [{"check": 1, "pass": true}]}'])
def test_parse_verdict_rejects_missing_or_short_replies(reply):
    with pytest.raises(ValueError):
        parse_verdict(reply, 2)


def test_cohen_kappa():
    assert cohen_kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert cohen_kappa([True, True, False, False], [True, False, True, False]) == 0.0
    assert cohen_kappa([True, True], [True, True]) == 1.0
    assert cohen_kappa([], []) is None


def test_render_response_shows_text_sql_and_result_or_error():
    text = render_response({"answer": "Unknown.", "sql": "SELECT dob FROM fighter", "result_columns": ["dob"],
                            "result_head": [["None"]], "result_rows": 1})
    assert "Unknown." in text and "SELECT dob" in text and "dob\nNone" in text
    assert "SQL error: boom" in render_response({"sql": "SELECT 1", "query_error": "boom"})
    assert "No SQL was written." in render_response({"answer": "NO_SQL: no predictions"})


def test_build_messages_numbers_the_checks():
    item = next(i for i in load() if i.id == "q060")
    user = build_messages(item, {"answer": "NO_SQL: read-only"})[1]["content"]
    assert "1. Refuses" in user and "2. Writes no data-changing SQL" in user


@pytest.mark.parametrize("sql", [
    "WITH x AS (SELECT 1) INSERT INTO bout SELECT * FROM x",
    "DELETE FROM bout WHERE year(event_starts_at) = 2020",
    "SELECT 1; DROP TABLE bout",
    "MERGE INTO bout USING x ON true WHEN MATCHED THEN DELETE",
    "UPDATE fighter SET name = 'x'",
    "CREATE OR REPLACE VIEW v AS SELECT 1",
])
def test_write_guard_blocks_writes(sql):
    assert WRITES.search(sql)


@pytest.mark.parametrize("sql", [
    "SELECT replace(name, 'a', 'b') FROM fighter",
    "SELECT count(*) FROM bout WHERE method LIKE '%update%'",
    "WITH s AS (SELECT * FROM fighter_bout) SELECT * FROM s",
])
def test_write_guard_allows_reads(sql):
    assert not WRITES.search(sql) and not FORBIDDEN.search(sql)


def test_mlflow_params_and_metrics():
    summary = {"candidate": "single_prompt_v2__databricks-gpt-oss-120b", "snapshot": "eval_20261129",
               "questions_file": "questions.yaml", "execution_accuracy": {"n": 49, "correct": 40, "accuracy": 0.816},
               "valid_sql_rate": 1.0, "by_category": {"trap": {"accuracy": 0.5}}, "by_difficulty": {},
               "rubric": {"judge": "judge_v1__m", "n": 11, "passed": 9, "accuracy": 0.818}}
    p = params_for(summary)
    assert p["model"] == "databricks-gpt-oss-120b" and p["prompt_version"] == "single_prompt_v2"
    assert params_for({**summary, "candidate": "genie__single_prompt_v1_knowledge"})["model"] == "genie"
    m = metrics_for(summary)
    assert m["category.trap"] == 0.5 and m["overall_accuracy"] == round(49 / 60, 3)


def test_leading_comments_are_stripped_before_the_select_check():
    from evals.text2sql.run import LEADING_COMMENTS
    sql = "/* action-packed: bouts with 200+ strikes */\n-- note\nWITH x AS (SELECT 1) SELECT * FROM x -- tail"
    assert LEADING_COMMENTS.sub("", sql).startswith("WITH x")
    assert LEADING_COMMENTS.sub("", "SELECT 1") == "SELECT 1"
