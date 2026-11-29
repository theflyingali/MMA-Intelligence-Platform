"""Title kinds and UFC title reigns (pure Python, no Spark)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from silver.ufcal_silver.reigns import (EVENTS_FILE, OVERRIDES_FILE, TitleEvent, build_reigns, load_bout_overrides,
                                        load_events, title_kind)

NAMES = {1: "Anderson", 2: "Rich", 3: "Chael", 4: "Chris", 5: "Interim Guy", 6: "Other"}


def bout(bid: int, day: str, a: int, b: int, winner: int | None, kind: str = "undisputed",
         division: str = "middleweight", outcome: str | None = None) -> dict:
    if outcome is None:
        outcome = "a_win" if winner == a else "b_win" if winner == b else "draw"
    return {"bout_id": bid, "event_starts_at": datetime.fromisoformat(day), "division_slug": division, "kind": kind,
            "outcome": outcome, "fighter_a_id": a, "fighter_a_name": NAMES[a], "fighter_b_id": b,
            "fighter_b_name": NAMES[b], "winner_fighter_id": winner}


def ev(day: str, name: str, kind: str, belt: str = "undisputed", division: str = "middleweight") -> TitleEvent:
    return TitleEvent(datetime.fromisoformat(day), division, name, kind, belt)


def summary(reigns) -> list[tuple]:
    return [(r.fighter_name, r.belt, r.won_at.date().isoformat(), r.defences,
             r.ended_at.date().isoformat() if r.ended_at else None, r.end_reason) for r in reigns]


@pytest.mark.parametrize("weight_class,expected", [
    ("Middleweight", "undisputed"), ("Women's Bantamweight", "undisputed"), ("Light Heavyweight", "undisputed"),
    ("Interim Heavyweight", "interim"), ("Superfight", "superfight"),
    ("Ultimate Fighter 28 Heavyweight", "tournament_final"), ("Road to 4 Lightweight", "tournament_final"),
    ("13 Heavyweight", "tournament_final"), ("Ultimate Japan Heavyweight", "tournament_final"),
    ("TUF Nations Canada vs. Australia Middleweight", "tournament_final"), ("1", "tournament_final"),
])
def test_title_kind_from_weight_class(weight_class, expected):
    assert title_kind(True, weight_class) == expected


def test_not_a_title():
    assert title_kind(False, "Middleweight") is None and title_kind(None, "Interim Heavyweight") is None


def test_win_defend_lose():
    r = build_reigns([bout(1, "2006-10-14", 1, 2, 1), bout(2, "2007-07-07", 1, 3, 1), bout(3, "2013-07-06", 1, 4, 4)])
    assert summary(r) == [("Anderson", "undisputed", "2006-10-14", 1, "2013-07-06", "lost"),
                          ("Chris", "undisputed", "2013-07-06", 0, None, "current")]
    assert r[0].title_fights == [1, 2, 3] and r[0].ended_bout_id == 3


def test_draw_keeps_the_title_without_a_defence():
    r = build_reigns([bout(1, "2010-01-01", 1, 2, 1), bout(2, "2011-01-01", 1, 3, None)])
    assert summary(r) == [("Anderson", "undisputed", "2010-01-01", 0, None, "current")]


def test_unrecorded_vacancy_is_flagged_not_guessed():
    r = build_reigns([bout(1, "2010-01-01", 1, 2, 1), bout(2, "2012-01-01", 3, 4, 3)])
    assert [x.end_reason for x in r] == ["unrecorded", "current"]


def test_curated_vacancy_and_interim_promotion():
    bouts = [bout(1, "2010-01-01", 1, 2, 1), bout(2, "2011-01-01", 5, 6, 5, kind="interim"),
             bout(3, "2012-06-01", 5, 3, 5)]
    events = [ev("2011-12-07", "Anderson", "vacated"), ev("2011-12-07", "Interim Guy", "promoted", belt="interim")]
    assert summary(build_reigns(bouts, events)) == [
        ("Anderson", "undisputed", "2010-01-01", 0, "2011-12-07", "vacated"),
        ("Interim Guy", "interim", "2011-01-01", 0, "2011-12-07", "promoted"),
        ("Interim Guy", "undisputed", "2011-12-07", 1, None, "current")]


def test_unification_bout_ends_the_interim_reign():
    bouts = [bout(1, "2010-01-01", 1, 2, 1), bout(2, "2011-01-01", 5, 6, 5, kind="interim"),
             bout(3, "2012-01-01", 1, 5, 5)]
    assert summary(build_reigns(bouts)) == [
        ("Anderson", "undisputed", "2010-01-01", 0, "2012-01-01", "lost"),
        ("Interim Guy", "interim", "2011-01-01", 0, "2012-01-01", "unified"),
        ("Interim Guy", "undisputed", "2012-01-01", 0, None, "current")]


def test_stripped_then_vacant_title_fight():
    bouts = [bout(1, "2010-01-01", 1, 2, 1), bout(2, "2011-06-01", 3, 4, 3)]
    r = build_reigns(bouts, [ev("2011-01-01", "Anderson", "stripped")])
    assert [x.end_reason for x in r] == ["stripped", "current"]


def test_awarded_title_starts_a_reign():
    r = build_reigns([bout(1, "2011-07-02", 1, 2, 1)], [ev("2010-12-16", "Anderson", "awarded")])
    assert summary(r) == [("Anderson", "undisputed", "2010-12-16", 1, None, "current")]
    assert r[0].won_how == "awarded" and r[0].won_bout_id is None


def test_curated_event_for_the_wrong_holder_fails_loudly():
    with pytest.raises(ValueError, match="does not hold"):
        build_reigns([bout(1, "2010-01-01", 1, 2, 1)], [ev("2011-01-01", "Rich", "vacated")])


def test_divisions_are_independent():
    r = build_reigns([bout(1, "2010-01-01", 1, 2, 1), bout(2, "2010-06-01", 1, 3, 1, division="light-heavyweight")])
    assert [(x.division_slug, x.end_reason) for x in r] == [("middleweight", "current"), ("light-heavyweight", "current")]


def test_curated_files_load():
    events = load_events()
    assert len(events) >= 40 and {e.event_type for e in events} <= {"vacated", "stripped", "promoted", "awarded"}
    assert all(e.belt in ("undisputed", "interim") for e in events)
    assert load_bout_overrides()[66006] == "interim"
    assert EVENTS_FILE.exists() and OVERRIDES_FILE.exists()


def test_bad_event_type_is_rejected(tmp_path: Path):
    p = tmp_path / "e.csv"
    p.write_text("# c\ndate,division_slug,belt,fighter,event_type,note\n2020-01-01,flyweight,undisputed,X,retired,\n")
    with pytest.raises(ValueError, match="unknown event_type"):
        load_events(p)
