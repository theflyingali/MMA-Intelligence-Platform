"""Display rules for the dashboard: corners, results, nulls, escaping and search."""

from datetime import date

import pandas as pd
import pytest

from app import display as d


def bout(**kw):
    base = dict(fighter_a_id=1, fighter_a_name="Alpha", fighter_b_id=2, fighter_b_name="Bravo",
                outcome="a_win", winner_fighter_id=1, corner_reliable=True)
    base.update(kw)
    return base


@pytest.mark.parametrize("reliable", [True, False, None])
def test_decided_bout_lists_winner_first_and_never_claims_corner_order(reliable):
    h = d.bout_headline(bout(outcome="b_win", winner_fighter_id=2, corner_reliable=reliable))
    assert (h.first_name, h.connector, h.second_name) == ("Bravo", "def.", "Alpha")
    assert h.corner_order is False
    assert d.order_note(h, reliable) == "Winner listed first."


def test_undecided_bout_shows_corner_order_only_when_reliable():
    reliable = d.bout_headline(bout(outcome="draw", winner_fighter_id=None, corner_reliable=True))
    unreliable = d.bout_headline(bout(outcome="draw", winner_fighter_id=None, corner_reliable=False))
    missing = d.bout_headline(bout(outcome="no_contest", winner_fighter_id=None, corner_reliable=pd.NA))
    assert reliable.corner_order and reliable.note == "Draw"
    assert not unreliable.corner_order and not missing.corner_order
    assert "corner A" in d.order_note(reliable, True)
    assert "not a real corner" in d.order_note(unreliable, False)
    assert "corner A" not in d.order_note(unreliable, False)


def test_unknown_outcome_has_no_winner():
    h = d.bout_headline(bout(outcome="unknown", winner_fighter_id=None))
    assert h.connector == "vs" and h.note == "Result unknown"
    assert d.fighter_result("unknown", None, 1) == "Unknown"
    assert d.fighter_result("a_win", None, 1) == "Unknown"  # decided but winner missing upstream


@pytest.mark.parametrize("outcome,winner,fighter,expected", [
    ("a_win", 1, 1, "Win"), ("a_win", 1, 2, "Loss"), ("b_win", 2, 1, "Loss"),
    ("draw", None, 1, "Draw"), ("no_contest", None, 2, "No contest"), (None, None, 1, "Unknown"),
])
def test_fighter_result_ignores_corner(outcome, winner, fighter, expected):
    assert d.fighter_result(outcome, winner, fighter) == expected


def test_opponent():
    assert d.opponent(bout(), 1) == (2, "Bravo")
    assert d.opponent(bout(), 2) == (1, "Alpha")


@pytest.mark.parametrize("args,expected", [
    (("ko_tko", "Punches"), "KO/TKO (Punches)"),
    (("decision_unanimous", "Unanimous"), "Decision (unanimous)"),
    (("decision", "Split"), "Decision (split)"),
    (("draw", "Majority"), "Draw (majority)"),
    (("submission", "Submission"), "Submission"),
    ((None, None, "Overturned"), "Overturned"),
    ((None, None, None), d.DASH),
])
def test_method_label(args, expected):
    assert d.method_label(*args) == expected


@pytest.mark.parametrize("raw,expected", [
    ("Light heavyweight", "Light Heavyweight"), ("108lb Catchweight", "108lb Catchweight"),
    ("Women's Strawweight", "Women's Strawweight"), (None, d.DASH),
])
def test_tidy_weight_class(raw, expected):
    assert d.tidy_weight_class(raw) == expected


def test_null_formatting():
    for v in (None, pd.NA, float("nan"), pd.NaT, ""):
        assert d.missing(v)
    assert d.fmt_record(None, None, None) == d.DASH
    assert d.fmt_record(29, 1, 0, 0) == "29-1-0"
    assert d.fmt_record(5, 2, None, 1) == "5-2-0 (1 NC)"
    assert d.fmt_pct(pd.NA) == d.DASH and d.fmt_pct(0.584) == "58%"
    assert d.fmt_cm(None) == d.DASH and d.fmt_cm(177.8) == "178 cm"
    assert d.round_time(None, None) == d.DASH and d.round_time(2, "3:15") == "R2 3:15"
    assert d.fmt_seconds(125) == "2:05" and d.fmt_date(None) == d.DASH
    assert d.landed_of(5, None) == "5" and d.landed_of(5, 9) == "5 of 9"


def test_age():
    assert d.age_years(date(1991, 10, 27), date(2026, 11, 24)) == 35
    assert d.age_years(date(1991, 12, 1), date(2026, 11, 24)) == 34
    assert d.age_years(None, date(2026, 11, 24)) is None
    assert d.age_years(pd.NA, date(2026, 11, 24)) is None


def test_contender_series_is_its_own_org():
    assert d.org_key("ufc", True) == "dwcs"
    assert d.org_key("ufc", False) == "ufc"
    assert d.org_key("pfl", None) == "pfl"
    assert d.org_label("dwcs") == "Contender Series"


def test_parse_orgs_and_links():
    assert d.parse_orgs(None) == list(d.ORG_KEYS)
    assert d.parse_orgs("pfl,nonsense, RIZIN") == ["pfl", "rizin"]
    assert d.parse_orgs("nonsense") == list(d.ORG_KEYS)
    assert d.href("fighter", list(d.ORG_KEYS), id=7) == "?view=fighter&id=7"
    assert d.href("fighter", ["pfl"], id=7) == "?view=fighter&id=7&orgs=pfl"


def test_source_text_is_escaped():
    evil = '<script>alert(1)</script>'
    assert "<script>" not in d.esc(evil)
    assert "<script>" not in d.link(evil, '?view=x&"onmouseover=1')
    assert '"onmouseover' not in d.link("x", '?view=x&"onmouseover=1')
    table = d.html_table(["<b>"], [["cell"]])
    assert "<th>&lt;b&gt;</th>" in table
    assert "<thead>" not in d.html_table(None, [["a"]])


def test_dataset_summary_counts_methods():
    history = pd.DataFrame([
        dict(outcome="a_win", winner_fighter_id=1, method_normalized="ko_tko"),
        dict(outcome="b_win", winner_fighter_id=1, method_normalized="technical_submission"),
        dict(outcome="a_win", winner_fighter_id=9, method_normalized="decision_split"),
        dict(outcome="draw", winner_fighter_id=None, method_normalized="draw"),
        dict(outcome="unknown", winner_fighter_id=None, method_normalized="decision_split"),
        dict(outcome="a_win", winner_fighter_id=1, method_normalized=None),
    ])
    s = d.dataset_summary(history, 1)
    assert s["counts"] == {"Win": 3, "Loss": 1, "Draw": 1, "No contest": 0, "Unknown": 1}
    assert s["win_methods"] == {"KO/TKO": 1, "Submission": 1, "Decision": 0, "Other": 1}
    assert s["loss_methods"]["Decision"] == 1


def test_search_is_accent_insensitive_and_respects_orgs():
    index = pd.DataFrame([
        dict(fighter_id=1, name="Juan Díaz", nickname="Pegajoso", orgs="dwcs,ufc", bouts=3),
        dict(fighter_id=2, name="Nate Diaz", nickname=None, orgs="ufc", bouts=27),
        dict(fighter_id=3, name="Hassan Shaaban", nickname="Diaz", orgs="oktagon,pfl", bouts=9),
        dict(fighter_id=4, name="Unknown Orgs", nickname=None, orgs=None, bouts=0),
    ])
    assert list(d.search_fighters(index, "diaz", list(d.ORG_KEYS))["fighter_id"]) == [2, 3, 1]
    assert list(d.search_fighters(index, "DÍAZ", ["pfl"])["fighter_id"]) == [3]
    assert list(d.search_fighters(index, "juan diaz", ["dwcs"])["fighter_id"]) == [1]
    assert d.search_fighters(index, "   ", list(d.ORG_KEYS)).empty
    assert d.search_fighters(index, "orgs", list(d.ORG_KEYS)).empty


def test_freshness_note():
    assert d.freshness_note(pd.Timestamp("2026-11-22 18:09:52", tz="UTC")) == "Data last updated 22 Nov 2026."
    assert d.freshness_note(None) == ""
    assert d.freshness_note(pd.NaT) == ""


IMG = {"url": "https://cdn.example/a.webp", "license": "CC BY 3.0",
       "license_url": "https://creativecommons.org/licenses/by/3.0", "artist": "Новости <ННТ>",
       "source_page": "https://commons.wikimedia.org/wiki/File:A.png"}


def test_initials():
    assert d.initials("Islam Makhachev") == "IM"
    assert d.initials("Ian Machado Garry") == "IG"
    assert d.initials("Shogun") == "S"
    assert d.initials(None) == "?"


def test_photo_shows_credit_and_escapes():
    out = d.photo_html(IMG, "Islam Makhachev")
    assert '<img src="https://cdn.example/a.webp"' in out and 'alt="Photo of Islam Makhachev"' in out
    assert "Photo: Новости &lt;ННТ&gt;, " in out and ">CC BY 3.0</a>" in out and "Wikimedia Commons</a>" in out


def test_photo_without_credit_or_https_falls_back_to_initials():
    for bad in ({**IMG, "artist": None}, {**IMG, "license": float("nan")}, {**IMG, "url": "http://x/a.jpg"},
                {**IMG, "url": "javascript:alert(1)"}, None):
        out = d.photo_html(bad, "Islam Makhachev")
        assert "<img" not in out and ">IM</div>" in out


def test_photo_credit_without_links():
    out = d.photo_html({**IMG, "license": "Public domain", "license_url": None, "source_page": None}, "X")
    assert out.endswith("<figcaption>Photo: Новости &lt;ННТ&gt;, Public domain</figcaption></figure>")


# ------------------------------------------------------------------------------------- titles and reigns


@pytest.mark.parametrize("kind,expected", [
    ("undisputed", "Title fight"), ("interim", "Interim title fight"), ("superfight", "Superfight"),
    ("tournament_final", "Tournament final"), (None, ""), (pd.NA, ""), ("new_kind", "New kind"),
])
def test_title_kind_label(kind, expected):
    assert d.title_kind_label(kind) == expected


@pytest.mark.parametrize("slug,expected", [
    ("heavyweight", "Heavyweight"), ("light-heavyweight", "Light Heavyweight"),
    ("womens-bantamweight", "Women's Bantamweight"), (None, d.DASH),
])
def test_division_label(slug, expected):
    assert d.division_label(slug) == expected


def test_division_rank_heaviest_first_women_after_unknown_last():
    slugs = ["womens-strawweight", "flyweight", "catchweight", "heavyweight", "womens-featherweight"]
    assert sorted(slugs, key=d.division_rank) == [
        "heavyweight", "flyweight", "womens-featherweight", "womens-strawweight", "catchweight"]


@pytest.mark.parametrize("reason,expected", [
    ("lost", "Lost the title"), ("vacated", "Vacated"), ("stripped", "Stripped"),
    ("promoted", "Promoted to undisputed"), ("unified", "Won the undisputed title"),
    ("current", "Current champion"), ("unrecorded", "Not recorded"), (None, d.DASH),
])
def test_end_reason_label(reason, expected):
    assert d.end_reason_label(reason) == expected


def test_won_how_and_belt_labels():
    assert d.won_how_label("promoted") == "Promoted from interim"
    assert d.won_how_label("awarded").startswith("Awarded")
    assert d.won_how_label(None) == d.DASH
    assert d.belt_label("interim") == "Interim champion"
    assert d.belt_label("undisputed") == d.belt_label(None) == "Champion"


def test_reign_days_counts_current_reigns_to_today():
    today = date(2026, 11, 29)
    assert d.reign_days(date(2006, 10, 14), date(2013, 7, 6), today) == 2457  # Anderson Silva
    assert d.reign_days(pd.Timestamp("2026-11-01"), pd.NaT, today) == 28
    assert d.reign_days("2026-11-01", None, today) == 28
    assert d.reign_days(None, None, today) is None
    assert d.fmt_days(2457) == "2,457 days" and d.fmt_days(1) == "1 day" and d.fmt_days(None) == d.DASH


def reigns():
    return pd.DataFrame([
        dict(fighter_id=1, fighter_name="Old", division_slug="middleweight", belt="undisputed",
             won_on=date(2006, 10, 14), ended_on=date(2013, 7, 6), defences=10),
        dict(fighter_id=2, fighter_name="Now", division_slug="middleweight", belt="undisputed",
             won_on=date(2025, 1, 1), ended_on=pd.NaT, defences=1),
        dict(fighter_id=3, fighter_name="Stopgap", division_slug="middleweight", belt="interim",
             won_on=date(2026, 6, 1), ended_on=None, defences=0),
        dict(fighter_id=4, fighter_name="Heavy", division_slug="heavyweight", belt="undisputed",
             won_on=date(2026, 9, 14), ended_on=None, defences=0),
        dict(fighter_id=5, fighter_name="Short", division_slug="heavyweight", belt="interim",
             won_on=date(2000, 1, 1), ended_on=date(2009, 1, 1), defences=0),
    ])


def test_current_champions_by_division_undisputed_first():
    cur = d.current_champions(reigns())
    assert list(cur["fighter_name"]) == ["Heavy", "Now", "Stopgap"]


def test_longest_reigns_undisputed_only_and_counts_current_to_today():
    longest = d.longest_reigns(reigns(), date(2026, 11, 29), limit=2)
    assert list(longest["fighter_name"]) == ["Old", "Now"]  # the longer interim reign is left out
    assert list(longest["is_current"]) == [False, True]
    assert longest["days"].iloc[1] == (date(2026, 11, 29) - date(2025, 1, 1)).days


@pytest.mark.parametrize("column,direction,expected", [
    (None, None, ("division", False)), ("days", "desc", ("days", True)), ("days", "asc", ("days", False)),
    ("bogus", "desc", ("division", True)), ("won", "sideways", ("won", False)),
])
def test_parse_sort(column, direction, expected):
    assert d.parse_sort(column, direction, d.CHAMPION_SORT_COLUMNS) == expected


def test_every_sort_column_sorts_and_womens_split():
    cur = d.with_reign_days(d.current_champions(reigns()), date(2026, 11, 29))
    for column in d.CHAMPION_SORT_COLUMNS:
        assert len(d.sort_champions(cur, column, True)) == len(cur)
    assert d.is_womens("womens-flyweight") and not d.is_womens("flyweight") and not d.is_womens(None)


def test_sort_champions_by_column_with_division_as_tiebreak():
    cur = d.with_reign_days(d.current_champions(reigns()), date(2026, 11, 29))
    assert list(d.sort_champions(cur, "division", False)["fighter_name"]) == ["Heavy", "Now", "Stopgap"]
    assert list(d.sort_champions(cur, "division", True)["fighter_name"]) == ["Now", "Stopgap", "Heavy"]
    assert list(d.sort_champions(cur, "days", True)["fighter_name"]) == ["Now", "Stopgap", "Heavy"]
    assert list(d.sort_champions(cur, "champion", False)["fighter_name"]) == ["Heavy", "Now", "Stopgap"]
    assert list(d.sort_champions(cur, "defences", True)["fighter_name"]) == ["Now", "Heavy", "Stopgap"]


def test_last_fight_from_the_champions_side_and_missing():
    row = dict(bout_id=9, event_starts_at=pd.Timestamp("2026-08-15"), outcome="b_win", fighter_a_id=7,
               fighter_a_name="Challenger", fighter_b_id=1, fighter_b_name="Champ", winner_fighter_id=1,
               method="Decision", method_normalized="decision_unanimous", finish_detail=None, title_kind="undisputed")
    lf = d.last_fight(row, 1)
    assert (lf.result, lf.opponent_name, lf.date, lf.method, lf.title) == (
        "Win", "Challenger", "15 Aug 2026", "Decision (unanimous)", "Title fight")
    assert d.last_fight(dict(row, title_kind=None, outcome="draw", winner_fighter_id=None), 1).result == "Draw"
    assert d.last_fight(None, 1) is None and d.last_fight({"bout_id": None}, 1) is None


@pytest.mark.parametrize("result,expected", [
    ("Win", "def."), ("Loss", "Lost to"), ("Draw", "Draw vs"), ("No contest", "No contest vs"), ("Unknown", "vs"),
])
def test_last_fight_lead(result, expected):
    assert d.last_fight_lead(result) == expected
