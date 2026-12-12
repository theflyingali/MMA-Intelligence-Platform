"""Render, check and (with explicit approval) create the serving views in `views.sql`.

    python -m serving.build print --source mma.silver --target mma.serving      # the DDL, nothing runs
    python -m serving.build check --source mma.eval_20261129                     # read-only: runs each view's SELECT inline
    python -m serving.build apply --source mma.silver --target mma.serving       # owner credentials: creates the views

`check` creates nothing: each view is inlined as a CTE, row counts are printed, and a few eval questions are
answered from the views and compared with their reference SQL on the same source (so the rules built into the
views are tested against the owner-reviewed answers). `apply` needs the owner's credentials (it creates a schema
and views); grants are in `grants.sql` and are applied by hand.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from string import Template

HERE = Path(__file__).parent
BLOCK = re.compile(r"^-- view: (\w+) \| (.+?)\n(.*?)(?=^-- view: |\Z)", re.S | re.M)


@dataclass(frozen=True)
class View:
    name: str
    comment: str
    body: str


def load(source: str, path: Path = HERE / "views.sql") -> list[View]:
    text = Template(path.read_text(encoding="utf-8")).substitute(source=source)
    views = [View(n, c.strip(), b.strip().rstrip(";").strip()) for n, c, b in BLOCK.findall(text)]
    if not views:
        raise ValueError(f"no views found in {path}")
    return views


def ddl(views: list[View], target: str) -> list[str]:
    out = [f"CREATE SCHEMA IF NOT EXISTS {target} COMMENT 'Read-only views for the ask-the-stats agent, rules built in'"]
    for v in views:
        comment = v.comment.replace("'", "\\'")
        out.append(f"CREATE OR REPLACE VIEW {target}.{v.name} COMMENT '{comment}' AS\n{v.body}")
    return out


def inline(views: list[View], sql: str) -> str:
    """The query with every view it names defined as a CTE, so it runs without creating anything."""
    used = [v for v in views if re.search(rf"\b{v.name}\b", sql)]
    return "WITH " + ",\n".join(f"{v.name} AS ({v.body})" for v in used) + "\n" + sql if used else sql


# Eval questions answered from the views: (item id, question set, SQL over the views). Each must match the
# item's reference SQL on the same source, which shows the built-in rules agree with the owner's answers.
CHECKS = [
    ("q004", "questions.yaml", "SELECT fighter_name, wins FROM win_streaks WHERE promotion = 'ufc' AND is_current ORDER BY wins DESC LIMIT 5"),
    ("q005", "questions.yaml", "SELECT fighter_name, wins FROM win_streaks WHERE promotion = 'ufc' ORDER BY wins DESC LIMIT 5"),
    ("q009", "questions.yaml", "SELECT fighter_name, takedown_defence FROM ufc_career_stats WHERE takedown_defence IS NOT NULL ORDER BY takedown_defence DESC, takedowns_faced DESC LIMIT 5"),
    ("q016", "questions.yaml", "SELECT count(*) AS fighters FROM fighters WHERE is_current_ufc"),
    ("q033", "questions.yaml", "SELECT division, count(*) AS fights, avg(CASE WHEN is_finish THEN 1.0 ELSE 0.0 END) AS finish_rate FROM fights WHERE is_official_ufc AND is_decided AND division IS NOT NULL GROUP BY division HAVING count(*) >= 100 ORDER BY finish_rate DESC"),
    ("q050", "questions.yaml", "SELECT count(*) AS n, avg(CASE WHEN result = 'win' THEN 1.0 ELSE 0.0 END) AS corner_a_win_rate FROM fighter_fights WHERE is_official_ufc AND is_title_fight AND corner = 'a' AND is_decided"),
    ("h01", "questions_holdout.yaml", "SELECT fighter_name, takedown_accuracy FROM ufc_career_stats WHERE takedown_accuracy IS NOT NULL ORDER BY takedown_accuracy DESC, takedowns_attempted DESC LIMIT 5"),
    ("h02", "questions_holdout.yaml", "SELECT name, ufc_wins FROM fighters WHERE is_current_ufc ORDER BY ufc_wins DESC LIMIT 5"),
    ("h06", "questions_holdout.yaml", "SELECT count(*) AS title_fights FROM fights WHERE is_official_ufc AND is_title_fight AND year(fight_date) = 2025"),
    ("h07", "questions_holdout.yaml", "SELECT fighter_name, division FROM title_reigns WHERE promotion = 'ufc' AND is_current AND belt = 'undisputed' AND division LIKE 'womens-%'"),
    ("h09", "questions_holdout.yaml", "SELECT count(*) AS n, avg(CASE WHEN favourite_won THEN 1.0 ELSE 0.0 END) AS favourite_win_rate FROM fight_odds WHERE is_official_ufc AND is_title_fight AND favourite_won IS NOT NULL"),
    ("h11", "questions_holdout.yaml", "SELECT count(*) AS fights, avg(fight_minutes) AS avg_minutes FROM fights WHERE is_official_ufc AND division = 'flyweight' AND fight_date >= '2020-01-01' AND outcome <> 'unknown' AND fight_minutes IS NOT NULL"),
]


def check(source: str) -> int:
    sys.path.insert(0, str(HERE.parent))
    from evals.text2sql.compare import score
    from evals.text2sql.questions import load as load_items
    from evals.text2sql.snapshot import client

    views = load(source)
    schema = source.split(".", 1)[1]
    c = client(schema=schema)
    failures = 0
    for v in views:
        n = c.query(inline(views, f"SELECT count(*) AS n FROM {v.name}")).iloc[0, 0]
        print(f"{v.name}: {n} rows", flush=True)
    items = {f: {i.id: i for i in load_items(HERE.parent / "evals" / "text2sql" / f)}
             for f in {f for _, f, _ in CHECKS}}
    for qid, f, sql in CHECKS:
        item = items[f][qid]
        ref = c.query(item.reference_sql)
        got = c.query(inline(views, sql))
        s = score(item.answer_type, ref, got, item.answer_columns)
        failures += not s.correct
        print(f"{qid} {'PASS' if s.correct else 'FAIL'}  {s.reason[:120]}", flush=True)
    return failures


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["print", "check", "apply"])
    p.add_argument("--source", default="mma.silver")
    p.add_argument("--target", default="mma.serving")
    args = p.parse_args(argv)
    if args.action == "print":
        print(";\n\n".join(ddl(load(args.source), args.target)) + ";")
        return 0
    if args.action == "check":
        return 1 if check(args.source) else 0
    sys.path.insert(0, str(HERE.parent))
    from evals.text2sql.snapshot import client, execute

    c = client()
    for stmt in ddl(load(args.source), args.target):
        execute(c, stmt)
        print(stmt.splitlines()[0], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
