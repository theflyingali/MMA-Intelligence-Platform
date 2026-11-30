"""Visual components: photo credits, corner-neutral colouring, escaping, nulls and the maths behind the bars."""

from datetime import date

import pandas as pd
import pytest

from app import visuals as v

IMG = {"url": "https://cdn.example/a.webp", "license": "CC BY 3.0",
       "license_url": "https://creativecommons.org/licenses/by/3.0", "artist": "Новости <ННТ>",
       "source_page": "https://commons.wikimedia.org/wiki/File:A.png"}
ALL = v.d.ALL


def bout(**kw):
    base = dict(bout_id=10, fighter_a_id=1, fighter_a_name="Alpha", fighter_b_id=2, fighter_b_name="Bravo",
                outcome="b_win", winner_fighter_id=2, corner_reliable=True, method_normalized="ko_tko",
                finish_detail="Punches", method="KO/TKO", end_round=1, end_time="3:50", weight_class="lightweight",
                title_kind=None, has_round_stats=True)
    base.update(kw)
    return base


# ------------------------------------------------------------------------------------- photos


def test_avatar_shows_photo_over_initials_with_credit_as_tooltip():
    out = v.avatar(IMG, "Islam Makhachev")
    assert "background-image:url('https://cdn.example/a.webp')" in out and '<span class="ini">IM</span>' in out
    assert 'aria-label="Photo of Islam Makhachev"' in out and "<img" not in out
    assert 'title="Photo: Новости &lt;ННТ&gt;, CC BY 3.0, via Wikimedia Commons"' in out
    assert "credit" not in out  # no caption next to the photo


@pytest.mark.parametrize("bad", [{**IMG, "artist": None}, {**IMG, "license": float("nan")},
                                 {**IMG, "url": "http://x/a.jpg"}, {**IMG, "url": "javascript:alert(1)"}, None])
def test_avatar_without_full_credit_or_https_shows_initials_only(bad):
    out = v.avatar(bad, "Islam Makhachev")
    assert "background-image" not in out and "title=" not in out and ">IM</span>" in out
    assert 'aria-label="No photo of Islam Makhachev"' in out


def test_avatar_url_cannot_break_out_of_css():
    assert "url('https://x/a%27b%28c%29.jpg')" in v.avatar({**IMG, "url": "https://x/a'b(c).jpg"}, "X")


def test_credits_table_lists_only_credited_photos_by_name():
    rows = [{**IMG, "fighter_id": 2, "name": "Zed"}, {**IMG, "fighter_id": 1, "name": "Ábel", "license_url": None},
            {**IMG, "fighter_id": 3, "name": "No Credit", "artist": None}]
    out = v.credits_table(rows, ALL)
    assert out.index("Ábel") < out.index("Zed") and "No Credit" not in out
    assert ">CC BY 3.0</a>" in out and "<span class=\"nowrap\">CC BY 3.0</span>" in out and "Wikimedia Commons</a>" in out
    assert v.credits_table([], ALL) == ""


def test_avatar_colour_is_stable_per_name():
    assert v.hue("Jon Jones") == v.hue("Jon Jones") and 0 <= v.hue("Jon Jones") < 360


# ------------------------------------------------------------------------------------- small pieces


def test_flag():
    assert v.flag("br") == "\U0001F1E7\U0001F1F7"
    for bad in (None, pd.NA, "", "USA", "1A", "É1"):
        assert v.flag(bad) == ""


def test_method_chip_colours_by_group_and_keeps_detail():
    assert v.method_chip("ko_tko", "Punches") == (
        '<span class="chip m-ko"><i>👊</i>KO/TKO</span> <span class="dim">Punches</span>')
    assert v.method_chip("decision_split") == '<span class="chip m-dec"><i>⚖️</i>Decision (split)</span>'
    assert 'class="chip m-sub"' in v.method_chip("technical_submission")
    assert 'class="chip m-oth"' in v.method_chip(None, None, "Overturned")
    assert v.method_detail("submission", "Rear-Naked Choke") == "Rear-Naked Choke"


def test_split_title():
    assert v.split_title("UFC 334: Gane vs Hokit") == ("UFC 334", "Gane vs Hokit")
    assert v.split_title("RIZIN 55") == ("", "RIZIN 55")
    assert v.split_title(None) == ("", "")


# ------------------------------------------------------------------------------------- bars


def test_stacked_bar_skips_zeros_and_handles_empty():
    out = v.method_bar({"KO/TKO": 1, "Submission": 0, "Decision": 3})
    assert "width:25.00%" in out and "width:75.00%" in out and "Submission" not in out
    assert v.method_bar({}) == ""


def test_finish_rate_and_card_counts_ignore_draws():
    played = pd.DataFrame([bout(), bout(method_normalized="decision_unanimous"), bout(outcome="draw", method_normalized="draw")])
    counts = v.card_method_counts(played)
    assert counts == {"KO/TKO": 1, "Submission": 0, "Decision": 1, "Other": 0}
    assert v.finish_rate(counts) == 0.5 and v.finish_rate(dict.fromkeys(counts, 0)) is None


def test_form_guide_newest_first_and_capped():
    out = v.form_guide(["Win", "Loss", "Draw", "No contest", "Unknown", "Win"])
    assert out.count('class="res ') == 5 and out.index("res-W") < out.index("res-L") and "Last 5" in out
    assert v.form_guide([]) == ""


# ------------------------------------------------------------------------------------- percentiles


def test_parse_quantiles_from_json_strings():
    assert v.parse_quantiles('["2.5","1.0",null]') == [1.0, 2.5]
    assert v.parse_quantiles(None) == [] and v.parse_quantiles("not json") == [] and v.parse_quantiles([3, 1]) == [1, 3]


def test_percentile_direction():
    qs = [float(i) for i in range(1, 100)]  # 1..99
    assert v.percentile(50, qs) == 51
    assert v.percentile(50, qs, higher_is_better=False) == 49
    assert v.percentile(1000, qs) == 100 and v.percentile(-1, qs) == 0
    assert v.percentile(None, qs) is None and v.percentile(5, []) is None


def test_meter_hides_bar_when_not_comparable():
    spec = v.STRIKING[0]
    assert "track" not in v.meter(spec, 4.2, None) and "Not enough fights" in v.meter(spec, 4.2, None)
    assert "Better than 72% of fighters" in v.meter(spec, 4.2, 72)
    assert "Absorbs less than 10%" in v.meter(v.STRIKING[2], 6.0, 10)
    assert v.d.DASH in v.meter(spec, None, None) and "Not enough" not in v.meter(spec, None, None)


# ------------------------------------------------------------------------------------- corners and results


def test_bout_card_lists_winner_first_without_corner_colours():
    out = v.bout_card(bout(), ALL)
    assert out.index("Bravo") < out.index("Alpha") and "res-W" in out and "side right lose" in out
    for word in ("red", "blue", "corner"):
        assert word not in out.lower()


def test_bout_card_undecided_keeps_order_and_shows_result():
    out = v.bout_card(bout(outcome="draw", winner_fighter_id=None, method_normalized="draw"), ALL)
    assert out.index("Alpha") < out.index("Bravo") and ">Draw</div>" in out and "res-W" not in out and " lose" not in out


def test_compare_rows_highlight_only_the_winner_and_skip_empty_rows():
    rows = [v.Compare("Sig", 26.0, 16.0, "26", "16", "of 35", "of 38"), v.Compare("None", None, None, "–", "–")]
    out = v.compare_rows(rows, "Win<er>", "Other", "left")
    assert out.count('class="hi"') == 1 and "width:100.0%" in out and "width:61.5%" in out
    assert "None" not in out and "Win&lt;er&gt;" in out
    assert 'class="hi"' not in v.compare_rows(rows, "A", "B", None)


def test_history_row_from_fighters_side():
    row = {**bout(), "event_id": 5, "event_title": "UFC 1", "event_starts_at": "2020-01-01", "org_key": "ufc"}
    loss = v.history_row(row, 1, ALL)
    assert 'class="hrow r-L"' in loss and "Bravo" in loss and "Punches · R1 3:50" in loss
    assert 'class="hrow r-W"' in v.history_row(row, 2, ALL)


# ------------------------------------------------------------------------------------- champions and events


def test_reign_timeline_positions_and_labels():
    reigns = pd.DataFrame([
        dict(fighter_id=1, fighter_name="Old Champ", belt="undisputed", won_on="2000-01-01", ended_on="2010-01-01", days=3653),
        dict(fighter_id=2, fighter_name="New Champ", belt="undisputed", won_on="2010-01-01", ended_on=None, days=7305),
        dict(fighter_id=3, fighter_name="Tiny Interim", belt="interim", won_on="2015-01-01", ended_on="2015-01-10", days=9),
    ])
    out = v.reign_timeline(reigns, date(2020, 1, 1), ALL)
    assert 'style="left:0.00%;width:50.01%">Champ</a>' in out and "seg g1 cur" in out
    assert 'class="seg int"' in out and ">Tiny</a>" not in out and "–</a>" not in out
    assert "Interim" in out and ">2010<" in out
    assert v.reign_timeline(reigns.iloc[0:0], date(2020, 1, 1), ALL) == ""


def test_event_grid_groups_by_month_and_escapes():
    events = [dict(event_id=1, starts_at=pd.Timestamp("2026-11-21"), org_key="ufc", title_clean="UFC <1>: A vs B",
                   venue_city="Doha", venue_country=None, is_ppv=True, played_bouts=12),
              dict(event_id=2, starts_at=pd.Timestamp("2026-10-03"), org_key="rizin", title_clean="RIZIN 55",
                   venue_city=None, venue_country=None, is_ppv=False, played_bouts=0)]
    out = v.event_grid_by_month(events, ALL)
    assert out.count('class="month"') == 2 and out.index("November 2026") < out.index("October 2026")
    assert "UFC &lt;1&gt;" in out and "UFC · PPV" in out and "📍 Doha" in out and "No fights listed" in out
    assert out.count("<div") == out.count("</div>")


def test_fighter_card_meta_override():
    out = v.fighter_card({"fighter_id": 7, "name": "Jon Jones", "country_code": "US", "orgs": "ufc", "bouts": 1}, ALL)
    assert "UFC · 1 fight" in out and "href=\"?view=fighter&amp;id=7\"" in out
    assert "🏆 Heavyweight" in v.fighter_card({"fighter_id": 7, "name": "Jon Jones"}, ALL, meta="🏆 Heavyweight")


def test_photo_check_accepts_pandas_rows():
    row = pd.Series({**IMG, "fighter_name": "X"})
    assert v.has_credited_photo(row) and not v.has_credited_photo(None)


def test_ranking_card_champion_first_then_top_and_more():
    rows = pd.DataFrame([dict(division_slug="lightweight", rank=r, is_champion=r == 0, fighter_id=r + 1 if r != 3 else None,
                              fighter_name=f"F{r}", country_code="BR", movement=1 if r == 1 else None,
                              is_new=r == 2, url=None, license=None, license_url=None, artist=None, source_page=None)
                         for r in range(0, 9)])
    out = v.ranking_card(rows, ALL, top=5)
    assert out.index(">F0<") < out.index(">F1<") and 'class="rk champ"' in out and ">C<" in out
    assert "Ranks 6 to 8" in out and out.index("<details") < out.index(">F6<")
    assert "▲1" in out and ">NEW<" in out and "F3" in out and 'id=4"' not in out  # unmatched name has no link
    assert out.startswith('<div class="card rcard"><h4>Lightweight</h4>')


def test_division_title_and_p4p():
    assert v.division_title("mens-pound-for-pound") == "Men's pound-for-pound"
    assert v.division_title("pound-for-pound") == "Pound-for-pound" and v.is_p4p("womens-pound-for-pound")
    assert v.division_title("womens-flyweight") == "Women's Flyweight" and not v.is_p4p("lightweight")


def test_contender_series_card_is_styled_apart():
    e = dict(event_id=3, starts_at=pd.Timestamp("2026-10-13"), org_key="dwcs", title_clean="Dana White's Contender Series 96",
             venue_city="Las Vegas", venue_country=None, is_ppv=False, played_bouts=5, title_bouts=0)
    out = v.event_card(e, ALL)
    assert out.startswith('<a class="ecard series"') and "UFC · Contender Series" in out and "tag-series" in out
    assert 'class="ecard"' in v.event_card({**e, "org_key": "ufc"}, ALL)
