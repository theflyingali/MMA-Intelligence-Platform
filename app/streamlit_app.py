"""MMA Intelligence: Phase 1 dashboard (fighters and events), hosted outside Databricks.

Reads `mma.silver` through the SQL Statement Execution API (see `db.py`). Navigation lives in the URL
(`?view=fighter&id=397&orgs=ufc,pfl`) so every page can be linked to. All results are cached for six hours;
search filters a cached fighter list in the browser session, so typing never queries the warehouse.
"""

from __future__ import annotations

import importlib
import logging
import os
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

import db
import display as d
import queries as q
import visuals as v

# A redeploy (or a local file change) re-runs this script but keeps imported modules cached in the process, so
# new helpers would be missing (AttributeError) until a reboot. `display` and `queries` are pure and cheap, so
# reload them on every run (`visuals` too). `db` is not reloaded: the cached client and `db.QueryError` must keep one identity.
d = importlib.reload(d)
q = importlib.reload(q)
v = importlib.reload(v)  # after display, which it imports

CACHE_TTL_S = 6 * 60 * 60  # silver refreshes every few days at most
log = logging.getLogger("mma_app")
if not log.handlers:  # one line per warehouse statement, for latency and cost monitoring
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)

st.set_page_config(page_title="MMA Intelligence", page_icon="🥊", layout="wide", initial_sidebar_state="collapsed")

CSS_PATH = Path(__file__).with_name("style.css")


def css() -> str:
    """The stylesheet, read on every run so a redeploy never serves stale styles (it is small)."""
    return f"<style>{CSS_PATH.read_text(encoding='utf-8')}</style>"


# --------------------------------------------------------------------------------------------- data


def _config_values() -> dict[str, Any]:
    """Streamlit secrets win over environment variables (local development uses the environment)."""
    values: dict[str, Any] = dict(os.environ)
    try:
        values.update({k: v for k, v in st.secrets.items() if isinstance(v, str)})
    except Exception:  # no secrets file: fine locally
        pass
    return values


@st.cache_resource(show_spinner=False)
def _client() -> db.SqlClient:
    return db.SqlClient(db.Settings.from_mapping(_config_values()))


@st.cache_data(ttl=CACHE_TTL_S, show_spinner=False, max_entries=2000)
def _fetch(name: str, **params: Any) -> pd.DataFrame:
    return _client().query(getattr(q, name), params)


def load(name: str, **params: Any) -> pd.DataFrame:
    """Cached query; on failure show a friendly message and stop the page (details go to the log)."""
    try:
        with st.spinner("Loading… the database can take a few seconds to wake up."):
            return _fetch(name, **params)
    except db.QueryError as exc:
        log.error("query %s failed: %s", name, exc)
        st.error("The data service is not available right now. Please try again in a minute.")
        footer(with_freshness=False)
        st.stop()
    raise AssertionError("unreachable")


def events_frame() -> pd.DataFrame:
    events = load("EVENTS").copy()
    events["org_key"] = [d.org_key(o, c) for o, c in zip(events["org"], events["is_contender_series"])]
    return events




def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


# --------------------------------------------------------------------------------------------- layout

NAV = [("Events", "events", {"events", "event", "fight"}), ("Fighters", "fighters", {"fighters", "fighter"}),
       ("Champions", "champions", {"champions"}), ("About the data", "about", {"about"})]


def _freshness() -> str:
    """Best effort: a failed lookup drops the note instead of stopping the page."""
    try:
        frame = _fetch("FRESHNESS")
    except db.QueryError as exc:
        log.warning("freshness lookup failed: %s", exc)
        return ""
    return d.freshness_note(frame["fetched_at"].iloc[0]) if len(frame) else ""


def footer(with_freshness: bool = True) -> None:
    note = _freshness() if with_freshness else ""
    html(f'<div class="footer">Data by <a href="{d.UFCALENDAR_URL}" target="_blank" rel="noopener">UFCalendar</a>. '
         f"{d.esc(note) + ' ' if note else ''}"
         "For display and analysis only. Not affiliated with any organisation.</div>")


def topbar(view: str, orgs: list[str]) -> list[str]:
    """Brand, page links and the organisation filter (pills). Returns the organisations to show."""
    links = "".join(f'<a class="{"on" if view in views else ""}" href="{d.esc(d.href(target, orgs))}" target="_self">'
                    f"{d.esc(label)}</a>" for label, target, views in NAV)
    html(f'<div class="topbar"><a class="brand" href="{d.esc(d.href("events", orgs))}" target="_self">'
         f'<span class="mark">◆</span>MMA <span class="accent">Intelligence</span></a><nav class="nav">{links}</nav></div>')
    chosen = st.pills("Organisations", options=list(d.ORG_KEYS), selection_mode="multi", default=orgs,
                      format_func=d.org_label, label_visibility="collapsed",
                      help="Contender Series is listed apart from official UFC events. None selected shows all.")
    chosen = list(chosen) or list(d.ORG_KEYS)
    if sorted(chosen) != sorted(orgs):
        if sorted(chosen) == sorted(d.ORG_KEYS):
            st.query_params.pop("orgs", None)
        else:
            st.query_params["orgs"] = ",".join(k for k in d.ORG_KEYS if k in chosen)
    return chosen


def _int_param(name: str) -> int | None:
    raw = st.query_params.get(name)
    try:
        return int(raw) if raw is not None else None
    except ValueError:
        return None


def reigns_frame() -> pd.DataFrame:
    """All UFC title reigns (tiny), with `days` counted up to today for current reigns."""
    return d.with_reign_days(load("TITLE_REIGNS"), date.today())


def bout_notes(row: pd.Series) -> str:
    """Title, sport and bonus badges for a bout card."""
    notes = [v.title_badge(row.get("title_kind"))]
    if not d.missing(row.get("sport")) and str(row["sport"]) != "mma":
        notes.append(v.badge(str(row["sport"]).replace("-", " ").capitalize()))
    if not d.missing(row.get("bonus")):
        notes.append(v.badge("💰 " + str(row["bonus"])))
    return "".join(notes)


def last_fight_html(row: dict[str, Any] | None, fighter_id: int, orgs: list[str]) -> str:
    """'Last fight: def. Opponent' over a muted 'date · method' line linking to the fight."""
    lf = d.last_fight(row, fighter_id)
    if lf is None:
        return '<span class="dim">No recorded fight</span>'
    lead = d.esc(d.last_fight_lead(lf.result))
    if lf.result == "Loss":
        lead = f'<span class="res-txt-L">{lead}</span>'
    detail = " · ".join(x for x in (lf.date, lf.method) if x and x != d.DASH)
    return (f'Last fight: {lead} {v.fighter_link(lf.opponent_id, lf.opponent_name, orgs)}<br>'
            f'<span class="dim">{d.link(detail, d.href("fight", orgs, id=int(lf.bout_id)))}</span>')


def bout_link(text: str, bout_id: Any, orgs: list[str]) -> str:
    """A date that links to the fight when the bout is known (awarded or promoted reigns have none)."""
    cell = d.link(text, d.href("fight", orgs, id=int(bout_id))) if not d.missing(bout_id) else d.esc(text)
    return f'<span class="nowrap">{cell}</span>'


def images_by_fighter(frame: pd.DataFrame) -> dict[int, dict[str, Any]]:
    return {int(r["fighter_id"]): r for r in frame.to_dict("records") if not d.missing(r.get("fighter_id"))}


# --------------------------------------------------------------------------------------------- pages


def page_events(orgs: list[str]) -> None:
    events = events_frame()
    events = events[events["org_key"].isin(orgs)]
    if events.empty:
        html(v.page_head("Events"))
        st.info("No events for the selected organisations.")
        return
    years = sorted({ts.year for ts in events["starts_at"].dropna()}, reverse=True)
    wanted = _int_param("year")
    html(v.page_head("Events", " · ".join(d.org_label(k) for k in orgs),
                     "Every card with full results. Pick an event for the fight card, or a fight for its stats."))
    c1, c2 = st.columns([1, 3])
    year = c1.selectbox("Year", years, index=years.index(wanted) if wanted in years else 0)
    if year != wanted:
        st.query_params["year"] = str(year)
    text = c2.text_input("Filter by title or place", placeholder="e.g. Las Vegas, UFC 300, Prague")
    shown = events[events["starts_at"].dt.year == year]
    if text.strip():
        needle = d.normalise(text)
        blob = (shown["title_clean"].map(d.normalise) + " " + shown["venue_city"].map(d.normalise) + " "
                + shown["venue_country"].map(d.normalise))
        shown = shown[blob.str.contains(needle, regex=False)]
    if shown.empty:
        st.info("No events match that filter.")
        return

    played = shown[shown["played_bouts"] > 0]
    if not text.strip() and year == years[0] and not played.empty:
        latest_event_banner(played.iloc[0], orgs)
    countries = shown["venue_country"].dropna().nunique()
    html(v.stat_tiles([(f"Events in {year}", f"{len(shown):,}"), ("Bouts", f"{int(shown['played_bouts'].sum()):,}"),
                       ("Countries", countries), ("Organisations", shown["org_key"].nunique())]))
    html(v.event_grid_by_month(shown.to_dict("records"), orgs))
    st.caption("Cancelled or postponed events are not listed.")


def latest_event_banner(e: pd.Series, orgs: list[str]) -> None:
    """The newest event with results: title, main event result and how the card's fights ended."""
    bouts = load("EVENT_BOUTS", event_id=int(e["event_id"]))
    played = bouts[bouts["outcome"] != "cancelled"].sort_values("ordering")
    if played.empty:
        return
    prefix, headline = v.split_title(e["title_clean"])
    place = ", ".join(str(x) for x in (e["venue_city"], e["venue_country"]) if not d.missing(x))
    main = played.iloc[0]
    h = d.bout_headline(main)
    who = (f'{v.fighter_link(h.first_id, h.first_name, orgs)} <span class="muted">def.</span> '
           f'{v.fighter_link(h.second_id, h.second_name, orgs)}' if h.connector == "def." else
           f'{v.fighter_link(h.first_id, h.first_name, orgs)} <span class="muted">vs</span> '
           f'{v.fighter_link(h.second_id, h.second_name, orgs)} {v.badge(h.note)}')
    counts = v.card_method_counts(played)
    rate = v.finish_rate(counts)
    url = d.href("event", orgs, id=int(e["event_id"]))
    html(f'<div class="banner" style="--org:{v.ORG_COLOURS.get(e["org_key"], "#E9B949")}">'
         f'<div class="eyebrow">Latest results · {d.esc(d.org_label(e["org_key"]))}{" · " + d.esc(prefix) if prefix else ""}</div>'
         f'<div class="h1">{d.esc(headline)}</div>'
         f'<div class="meta"><span>📅 {d.esc(d.fmt_date(e["starts_at"]))}</span>'
         + (f"<span>📍 {d.esc(place)}</span>" if place else "")
         + f'<span>🥊 {len(played)} bouts</span>' + (f"<span>⚡ {rate:.0%} finished</span>" if rate is not None else "")
         + f'</div><div class="main-ev"><span class="eyebrow">Main event</span><span class="who">{who}</span>'
         f'{v.method_chip(main.get("method_normalized"), main.get("finish_detail"), main.get("method"))}'
         f'<span class="muted">{d.esc(d.round_time(main.get("end_round"), main.get("end_time")))}</span></div>'
         f'<div style="margin-top:.9rem;max-width:560px">{v.method_bar(counts)}</div>'
         f'<a class="cta" href="{d.esc(url)}" target="_self">Full results ›</a></div>')


SECTION_LABELS = {"main": "Main card", "prelims": "Prelims", "early_prelims": "Early prelims"}


def page_event(orgs: list[str]) -> None:
    event_id = _int_param("id")
    events = events_frame()
    match = events[events["event_id"] == event_id] if event_id is not None else events.iloc[0:0]
    if match.empty:
        html(v.page_head("Event not found"))
        st.write("This event does not exist or is not listed (cancelled and postponed events are hidden).")
        return
    e = match.iloc[0]
    prefix, headline = v.split_title(e["title_clean"])
    place = ", ".join(str(x) for x in (e["venue_name"], e["venue_city"], e["venue_country"]) if not d.missing(x))
    tags = [d.org_label(e["org_key"])] + ([prefix] if prefix else []) + (["PPV"] if d.truthy(e["is_ppv"]) else [])
    html(f'<div class="banner" style="--org:{v.ORG_COLOURS.get(e["org_key"], "#E9B949")}">'
         f'<div class="eyebrow">{d.esc(" · ".join(tags))}</div><div class="h1">{d.esc(headline)}</div>'
         f'<div class="meta"><span>📅 {d.esc(d.fmt_date(e["starts_at"]))}</span>'
         + (f"<span>📍 {d.esc(place)}</span>" if place else "") + "</div></div>")
    bouts = load("EVENT_BOUTS", event_id=int(event_id))
    played = bouts[bouts["outcome"] != "cancelled"]
    if played.empty:
        st.info("The source lists no bouts for this event.")
        return
    counts = v.card_method_counts(played)
    rate = v.finish_rate(counts)
    titles = int(played["title_kind"].map(lambda k: bool(d.title_kind_label(k))).sum())
    html(v.stat_tiles([("Bouts", len(played)), ("KO/TKO", counts["KO/TKO"]), ("Submissions", counts["Submission"]),
                       ("Decisions", counts["Decision"]), ("Finish rate", f"{rate:.0%}" if rate is not None else d.DASH)]
                      + ([("Title fights", titles)] if titles else [])))
    html(f'<div style="margin:-.3rem 0 .4rem">{v.method_bar(counts, thick=True, legend=False)}</div>')
    for section in ["main", "prelims", "early_prelims"] + sorted(set(played["card_section"].dropna()) - set(SECTION_LABELS)):
        part = played[played["card_section"] == section]
        if part.empty:
            continue
        label = SECTION_LABELS.get(section, str(section).replace("_", " ").capitalize())
        html(v.section(label, f"{len(part)} bout{'s' if len(part) != 1 else ''}"))
        html('<div class="bouts">' + "".join(v.bout_card(b, orgs, bout_notes(b)) for _, b in part.iterrows()) + "</div>")
    cancelled = len(bouts) - len(played)
    if cancelled:
        st.caption(f"{cancelled} cancelled bout{'s' if cancelled > 1 else ''} not shown.")
    st.caption("Winners are listed first. Corner colours are not shown on cards.")


def page_fighters(orgs: list[str]) -> None:
    index = load("FIGHTER_INDEX")
    html(v.page_head("Fighters", f"{len(index):,} fighters",
                     "Search UFC, Contender Series, PFL, OKTAGON and RIZIN fighters by name or nickname."))
    query = st.text_input("Search by name or nickname", value=st.query_params.get("q", ""),
                          placeholder="e.g. Makhachev, Jiri Prochazka, The Eagle")
    if query != st.query_params.get("q", ""):
        if query:
            st.query_params["q"] = query
        else:
            st.query_params.pop("q", None)
    if not query.strip():
        if "ufc" in orgs:
            current = d.current_champions(reigns_frame())
            if not current.empty:
                html(v.section("Current UFC champions", "a good place to start"))
                cards = [v.fighter_card({"fighter_id": r["fighter_id"], "name": r["fighter_name"]}, orgs,
                                        meta=f'🏆 {"Interim " if r["belt"] == "interim" else ""}'
                                             f'{d.division_label(r["division_slug"])}')
                         for _, r in current.iterrows()]
                html('<div class="grid-sm">' + "".join(cards) + "</div>")
        return
    found = d.search_fighters(index, query, orgs, limit=48)
    if found.empty:
        st.info("No fighters match that search in the selected organisations.")
        return
    html(v.section("Results", f"{len(found)} match{'es' if len(found) != 1 else ''}"
                   + (" (first 48 shown)" if len(found) == 48 else "")))
    html('<div class="grid-sm">' + "".join(v.fighter_card(f, orgs) for _, f in found.iterrows()) + "</div>")


def page_fighter(orgs: list[str]) -> None:
    fighter_id = _int_param("id")
    profile = load("FIGHTER", fighter_id=fighter_id) if fighter_id is not None else pd.DataFrame()
    if profile.empty:
        html(v.page_head("Fighter not found"))
        return
    f = profile.iloc[0]
    fid = int(fighter_id)
    images = load("FIGHTER_IMAGE", fighter_id=fid)
    image = images.iloc[0].to_dict() if not images.empty else None
    history = load("FIGHTER_HISTORY", fighter_id=fid).copy()
    history["org_key"] = [d.org_key(o, c) for o, c in zip(history["org"], history["is_contender_series"])]
    shown = history[history["org_key"].isin(orgs)]
    summary = d.dataset_summary(shown, fid)
    c = summary["counts"]
    reigns = reigns_frame()
    reigns = reigns[reigns["fighter_id"] == fid].sort_values("won_on", ascending=False)

    held = reigns[reigns["is_current"]]
    belts = "".join(v.badge(f"🏆 UFC {d.division_label(r['division_slug'])} {d.belt_label(r['belt']).lower()}",
                            "badge badge-champ") for _, r in held.iterrows())
    latest_class = d.tidy_weight_class(history["weight_class"].iloc[0]) if not history.empty else d.DASH
    eyebrow = " · ".join(x for x in (v.flag_html(f["country_code"]) + d.esc(f["country_code"], ""),
                                     d.esc(latest_class) if latest_class != d.DASH else "",
                                     d.esc(f["team"], "")) if x)
    age = d.age_years(f["dob"], date.today())
    tiles = [("Age", age if age is not None else "Unknown"), ("Height", d.fmt_cm(f["height_cm"])),
             ("Reach", d.fmt_cm(f["reach_cm"])), ("Stance", f["stance"] if not d.missing(f["stance"]) else d.DASH)]
    form = [d.fighter_result(b["outcome"], b["winner_fighter_id"], fid) for _, b in shown.iterrows()]
    html(v.fighter_hero(f, image, eyebrow=eyebrow, belts=belts, tiles=tiles, form=form))
    if not d.missing(f["birthplace"]):
        st.caption(f"Born in {f['birthplace']}.")

    html(v.section("Record"))
    html('<div class="cols-2" style="grid-template-columns:repeat(auto-fit,minmax(240px,1fr))">'
         + v.record_card("Pro MMA (all promotions)", f["pro_mma_wins"], f["pro_mma_losses"], f["pro_mma_draws"], f["pro_mma_no_contests"])
         + v.record_card("UFC", f["ufc_wins"], f["ufc_losses"], f["ufc_draws"], f["ufc_no_contests"])
         + v.record_card("In this app's data", c["Win"], c["Loss"], c["Draw"], c["No contest"]) + "</div>")
    st.caption("Pro MMA and UFC records come from the source's fighter profile and can include fights outside "
               "this app. The last figure counts only the fights listed below (selected organisations).")
    others = load("FIGHTER_RECORDS", fighter_id=fid)
    others = others[~others["record_type"].isin(["pro_mma", "ufc"])]
    if not others.empty:
        with st.expander("Other records (amateur, kickboxing, grappling …)"):
            rows = [[d.esc(str(r["record_type"]).replace("_", " ").capitalize()),
                     d.fmt_record(r["wins"], r["losses"], r["draws"], r["no_contests"])] for _, r in others.iterrows()]
            html(d.html_table(["Record type", "W-L-D"], rows))

    if c["Win"] or c["Loss"]:
        html(v.section("How the fights end", "selected organisations"))
        html(f'<div class="cols-2"><div class="card"><h4>Wins · {c["Win"]}</h4>{v.method_breakdown(summary["win_methods"])}</div>'
             f'<div class="card"><h4>Losses · {c["Loss"]}</h4>{v.method_breakdown(summary["loss_methods"])}</div></div>')

    if not reigns.empty:
        html(v.section("Title history", "UFC"))
        if "ufc" not in orgs:
            st.caption("UFC title history is hidden because the UFC is not selected.")
        else:
            html('<div class="grid-sm">' + "".join(v.belt_card(r, orgs) for _, r in reigns.iterrows()) + "</div>")

    html(v.section("Career averages"))
    values = {col: f[col] for col in v.STAT_COLUMNS}
    if all(d.missing(x) for x in values.values()):
        st.caption("No career averages available for this fighter.")
    else:
        dist = load("STAT_PERCENTILES")
        quantiles = {col: v.parse_quantiles(dist[col].iloc[0]) for col in v.STAT_COLUMNS} if not dist.empty else {}
        comparable = not d.missing(f["stats_bouts"]) and int(f["stats_bouts"]) >= q.STAT_PERCENTILE_MIN_BOUTS
        html('<div class="cols-2">' + v.meters_card("Striking", v.STRIKING, values, quantiles, comparable)
             + v.meters_card("Grappling", v.GRAPPLING, values, quantiles, comparable) + "</div>")
        basis = f"based on {int(f['stats_bouts'])} bouts" if not d.missing(f["stats_bouts"]) else "basis not stated"
        peers = f"{int(dist['fighters'].iloc[0]):,} " if not dist.empty and not d.missing(dist["fighters"].iloc[0]) else ""
        st.caption(f"Averages as published by the source ({basis}). Bars compare with the {peers}fighters who have at "
                   f"least {q.STAT_PERCENTILE_MIN_BOUTS} bouts of stats; the mark is the median.")

    html(v.section("Fight history", f"{len(shown)} fight{'s' if len(shown) != 1 else ''}"))
    hidden = len(history) - len(shown)
    if hidden:
        st.caption(f"{hidden} fight{'s' if hidden > 1 else ''} in organisations you have not selected {'are' if hidden > 1 else 'is'} hidden.")
    if shown.empty:
        st.info("No fights in the selected organisations.")
    else:
        html('<div class="hist">' + "".join(v.history_row(b, fid, orgs) for _, b in shown.iterrows()) + "</div>")


STAT_ROWS: list[tuple[str, str, str | None]] = [
    ("Knockdowns", "knockdowns", None),
    ("Significant strikes", "sig_strikes_landed", "sig_strikes_attempted"),
    ("Total strikes", "total_strikes_landed", "total_strikes_attempted"),
    ("Head", "head_landed", "head_attempted"),
    ("Body", "body_landed", "body_attempted"),
    ("Leg", "leg_landed", "leg_attempted"),
    ("Takedowns", "takedowns_landed", "takedowns_attempted"),
    ("Submission attempts", "submission_attempts", None),
    ("Reversals", "reversals", None),
    ("Control time", "control_time_sec", None),
]


def _stat_compare(frames: list[pd.DataFrame], label: str, landed: str, attempted: str | None) -> v.Compare:
    """One mirrored-bar row: totals for each fighter, 'of attempted (accuracy)' as the small print."""
    vals: list[float | None] = []
    texts: list[str] = []
    subs: list[str] = []
    for frame in frames:
        if frame.empty or frame[landed].isna().all():
            vals.append(None), texts.append(d.DASH), subs.append("")
            continue
        total = int(frame[landed].sum())
        vals.append(float(total))
        texts.append(d.fmt_seconds(total) if landed == "control_time_sec" else str(total))
        att = None if attempted is None or frame[attempted].isna().all() else int(frame[attempted].sum())
        subs.append(f"of {att}" + (f" · {total / att:.0%}" if att else "") if att is not None else "")
    return v.Compare(label, vals[0], vals[1], texts[0], texts[1], subs[0], subs[1])


def page_fight(orgs: list[str]) -> None:
    bout_id = _int_param("id")
    fight = load("FIGHT", bout_id=bout_id) if bout_id is not None else pd.DataFrame()
    if fight.empty:
        html(v.page_head("Fight not found"))
        return
    b = fight.iloc[0]
    h = d.bout_headline(b)
    decided = h.connector == "def."
    ids = [-1 if d.missing(i) else int(i) for i in (h.first_id, h.second_id)]
    people = images_by_fighter(load("FIGHT_FIGHTERS", fighter_a=ids[0], fighter_b=ids[1]))
    first, second = people.get(ids[0], {}), people.get(ids[1], {})

    org = d.org_label(d.org_key(b["org"], b["is_contender_series"]))
    centre = (f'<div class="centre"><div class="eyebrow">{d.esc(org)} · {d.esc(d.fmt_date(b["event_starts_at"]))}</div>'
              f'<div class="def">{"def." if decided else d.esc(h.note or "vs")}</div>'
              f'{v.method_chip(b["method_normalized"], b["finish_detail"], b["method"])}'
              f'<div class="rt">{d.esc(d.round_time(b["end_round"], b["end_time"]))}</div>'
              + (f'<div class="small">of {int(b["scheduled_rounds"])} scheduled rounds</div>' if not d.missing(b["scheduled_rounds"]) else "")
              + f'<div class="small">{d.esc(d.tidy_weight_class(b["weight_class"]))}</div>{v.title_badge(b["title_kind"])}</div>')
    html(f'<div class="tape">'
         f'{v.corner_card(h.first_id, h.first_name, first or None, first.get("country_code"), orgs, "WIN" if decided else "")}'
         f'{centre}{v.corner_card(h.second_id, h.second_name, second or None, second.get("country_code"), orgs, lose=decided)}</div>')
    when = b["event_starts_at"]
    ages = [d.age_years(p.get("dob"), pd.Timestamp(when).date()) if p and not d.missing(when) else None for p in (first, second)]
    html(v.tale_of_tape([str(ages[0]) if ages[0] else d.DASH, d.fmt_cm(first.get("height_cm")), d.fmt_cm(first.get("reach_cm")),
                         d.DASH if d.missing(first.get("stance")) else str(first["stance"])],
                        [str(ages[1]) if ages[1] else d.DASH, d.fmt_cm(second.get("height_cm")), d.fmt_cm(second.get("reach_cm")),
                         d.DASH if d.missing(second.get("stance")) else str(second["stance"])],
                        ["Age at fight", "Height", "Reach", "Stance"]))
    st.caption(d.order_note(h, b["corner_reliable"]) + " Height, reach and stance are from the current profile.")

    facts = [("Event", d.link(b["event_title"], d.href("event", orgs, id=int(b["event_id"])))),
             ("Location", d.esc(", ".join(str(x) for x in (b["venue_city"], b["venue_country"]) if not d.missing(x)) or None)),
             ("Referee", d.esc(b["referee"])), ("Bonus", d.esc(b["bonus"]))]
    if not d.missing(b["sport"]) and str(b["sport"]) != "mma":
        facts.append(("Sport", d.esc(str(b["sport"]).replace("-", " ").capitalize())))
    html('<div class="facts">' + "".join(f'<div class="fact"><span>{k}</span>{val}</div>' for k, val in facts
                                         if val != d.DASH) + "</div>")

    html(v.section("Fight stats"))
    rounds = load("ROUND_STATS", bout_id=int(bout_id))
    if rounds.empty:
        st.info("No round-by-round stats for this fight. They are missing for about 6% of fights, mostly older "
                "events and early years of the smaller organisations.")
        return
    order = [i for i in ids if i != -1]
    if len(order) < 2:
        st.info("Stats need both fighters to be known.")
        return
    highlight = "left" if decided else None
    names = (h.first_name, h.second_name)
    numbers = sorted(int(r) for r in rounds["round_number"].dropna().unique())
    tabs = st.tabs(["Totals"] + [f"Round {n}" for n in numbers])
    for tab, rnd in zip(tabs, [None] + numbers):
        part = rounds if rnd is None else rounds[rounds["round_number"] == rnd]
        frames = [part[part["fighter_id"] == i] for i in order]
        rows = [_stat_compare(frames, label, landed, att) for label, landed, att in STAT_ROWS]
        tab.markdown(f'<div class="card">{v.compare_rows(rows, names[0], names[1], highlight)}</div>',
                     unsafe_allow_html=True)
    st.caption("Small print shows attempts and accuracy. Bars compare the two fighters on each line"
               + ("; the winner's side is gold." if decided else "."))


def page_champions(orgs: list[str]) -> None:
    html(v.page_head("Champions", "UFC title history",
                     "Current belt holders, every reign by division and the longest reigns. UFC undisputed and "
                     "interim titles; other organisations are not covered yet."))
    if "ufc" not in orgs:
        st.info("Title history covers the UFC only for now, and the UFC is not selected in the organisation "
                "filter. Select it above to see champions and reigns.")
        return
    reigns = reigns_frame()
    if reigns.empty:
        st.info("No title reigns are available right now.")
        return

    html(v.section("Current champions"))
    columns = d.CHAMPION_SORT_COLUMNS
    sort, desc = d.parse_sort(st.query_params.get("sort"), st.query_params.get("dir"), columns)
    keys = list(columns)
    c1, c2, _ = st.columns([1, 1, 2], vertical_alignment="bottom")
    sort = c1.selectbox("Sort by", keys, index=keys.index(sort), format_func=columns.get, key="champion_sort")
    order = c2.radio("Order", d.SORT_ORDERS, index=int(desc), horizontal=True, key="champion_order",
                     label_visibility="collapsed")
    desc = order == "Descending"
    for name, value, default in (("sort", sort, "division"), ("dir", "desc" if desc else "asc", "asc")):
        if value == default:
            st.query_params.pop(name, None)
        elif st.query_params.get(name) != value:
            st.query_params[name] = value
    current = d.sort_champions(d.current_champions(reigns), sort, desc)
    last_fights = {int(r["champion_id"]): r for r in load("CHAMPION_LAST_FIGHTS").to_dict("records")}
    photos = images_by_fighter(load("CHAMPION_IMAGES"))
    for title, part in (("Men's divisions", current[~current["division_slug"].map(d.is_womens)]),
                        ("Women's divisions", current[current["division_slug"].map(d.is_womens)])):
        if part.empty:
            continue
        cards = [v.champion_card(r, photos.get(int(r["fighter_id"])),
                                 last_fight_html(last_fights.get(int(r["fighter_id"])), int(r["fighter_id"]), orgs), orgs,
                                 d.href("champions", orgs, division=r["division_slug"], sort=st.query_params.get("sort"),
                                        dir=st.query_params.get("dir")))
                 for _, r in part.iterrows()]
        html(f'<div class="month">{d.esc(title)}</div><div class="grid-sm">{"".join(cards)}</div>')
    vacant = sorted(set(reigns["division_slug"]) - set(current["division_slug"]), key=d.division_rank)
    if vacant:
        st.caption("No current champion: " + ", ".join(d.division_label(x) for x in vacant) + ".")

    html(v.section("Reign history"))
    divisions = sorted(set(reigns["division_slug"].dropna()), key=d.division_rank)
    wanted = st.query_params.get("division")
    division = st.selectbox("Division", divisions, index=divisions.index(wanted) if wanted in divisions else 0,
                            format_func=d.division_label)
    if division != wanted:
        st.query_params["division"] = division
    lineage = reigns[reigns["division_slug"] == division].sort_values("won_on", ascending=False)
    html(f'<div class="card">{v.reign_timeline(lineage, date.today(), orgs)}</div>')
    st.caption("Each block is one reign on a time axis; hover for dates, click for the champion. The outlined block "
               "is the current champion.")
    rows = [[v.fighter_link(r["fighter_id"], r["fighter_name"], orgs) + (" " + v.badge("Interim") if r["belt"] == "interim" else ""),
             bout_link(d.fmt_date(r["won_on"]), r["won_bout_id"], orgs),
             d.esc(d.won_how_label(r["won_how"])),
             bout_link(d.fmt_date(r["ended_on"]), r["ended_bout_id"], orgs) if not r["is_current"] else v.badge("Current", "badge badge-title"),
             f'<span class="nowrap">{d.fmt_days(r["days"])}</span>', d.defences_text(r["defences"]),
             d.esc(d.end_reason_label(r["end_reason"]))] for _, r in lineage.iterrows()]
    with st.expander(f"All {len(lineage)} {d.division_label(division)} reigns as a table"):
        html(d.html_table(["Champion", "Won", "How won", "Ended", "Length", "Defences", "How it ended"], rows))
        st.caption("Newest first. Dates link to the fight where the title changed hands. Length counts days from "
                   "winning the belt to losing or giving it up, or to today for a current champion.")

    html(v.section("Longest reigns", "undisputed, all divisions"))
    html(f'<div class="card">{v.longest_reign_bars(d.longest_reigns(reigns, date.today(), limit=10), orgs)}</div>')


def page_about() -> None:
    html(v.page_head("About the data", "Sources and caveats"))
    st.markdown(f"""
Fighter profiles, events, results and round statistics for **UFC** (with Dana White's Contender Series listed
separately), **PFL**, **OKTAGON** and **RIZIN**, from the
<a href="{d.UFCALENDAR_URL}" target="_blank" rel="noopener">UFCalendar</a> fight API. The data is refreshed every
few days and is shown here for display and analysis only.

**Things to know**
- **Corners.** In parts of the source data the first-listed fighter is simply the winner (UFC before 2010,
  PFL and RIZIN throughout, OKTAGON before 2019), so the app lists winners first and does not show corner colours.
  On fight pages the winner's side is gold.
- **Round statistics** are missing for about 6% of fights, mostly early UFC events and the first years of the
  smaller organisations.
- **Records.** A fighter's pro MMA and UFC records come from the source's profile and can include fights outside
  this app. The "in this app's data" record counts only the fights listed on the fighter's page.
- **Career averages** are as published by the source. The bars compare a fighter with everyone who has at least
  {q.STAT_PERCENTILE_MIN_BOUTS} bouts of stats, so they show how a fighter ranks, not how good they are.
- **Missing details.** Some fighters have no date of birth, reach or stance; these show as a dash or "Unknown".
- **Photos** are Creative Commons images from Wikimedia Commons, each credited under the photo. Fighters without
  one show their initials.
- **Cancelled events** are not listed, and cancelled bouts are left off fight cards.
- One fight (a split decision) has no winner recorded at the source and is shown as "Unknown".

This is a personal, non-commercial learning project and is not affiliated with any organisation.
""", unsafe_allow_html=True)


# --------------------------------------------------------------------------------------------- main


def main() -> None:
    html(css())
    view = st.query_params.get("view", "events")
    orgs = topbar(view, d.parse_orgs(st.query_params.get("orgs")))
    pages = {"events": page_events, "event": page_event, "fighters": page_fighters, "fighter": page_fighter,
             "fight": page_fight, "champions": page_champions}
    if view == "about":
        page_about()
    else:
        pages.get(view, page_events)(orgs)
    footer()


main()
