"""serving/build.py: template parsing, DDL and inlining (no network)."""

from serving.build import CHECKS, ddl, inline, load


def test_all_views_parse_and_use_the_source():
    views = load("mma.eval_20261129")
    assert [v.name for v in views] == ["fights", "fighter_fights", "fighters", "ufc_career_stats", "win_streaks",
                                       "title_reigns", "events", "fight_odds", "round_stats"]
    assert all("$source" not in v.body and "mma.eval_20261129." in v.body for v in views)
    assert all(v.comment and not v.body.endswith(";") for v in views)


def test_views_avoid_words_the_eval_harness_blocks():
    from evals.text2sql.run import FORBIDDEN, WRITES
    for v in load("mma.silver"):
        assert not FORBIDDEN.search(v.body), v.name
        assert not WRITES.search(v.body), v.name


def test_ddl_creates_schema_then_views():
    stmts = ddl(load("mma.silver"), "mma.serving")
    assert stmts[0].startswith("CREATE SCHEMA IF NOT EXISTS mma.serving")
    assert stmts[1].startswith("CREATE OR REPLACE VIEW mma.serving.fights COMMENT '")
    assert len(stmts) == 10


def test_inline_defines_only_the_views_used():
    views = load("mma.silver")
    sql = inline(views, "SELECT count(*) FROM win_streaks")
    assert sql.startswith("WITH win_streaks AS (") and "fight_odds AS" not in sql
    assert inline(views, "SELECT 1") == "SELECT 1"
    assert len(CHECKS) == 12
