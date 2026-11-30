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


def load_optional(name: str, **params: Any) -> pd.DataFrame:
    """Cached query for an extra (rankings, board champions): a failure leaves the section out, not the page."""
    try:
        return _fetch(name, **params)
    except db.QueryError as exc:
        log.warning("optional query %s failed: %s", name, exc)
        return pd.DataFrame()


def events_frame() -> pd.DataFrame:
    events = load("EVENTS").copy()
    events["org_key"] = [d.org_key(o, c) for o, c in zip(events["org"], events["is_contender_series"])]
    return events






def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


# --------------------------------------------------------------------------------------------- layout

NAV = [("Events", "events", {"events", "event", "fight"}), ("Fighters", "fighters", {"fighters", "fighter"}),
       ("Champions", "champions", {"champions"}), ("About the data", "about", {"about"})]
SCOPED_VIEWS = {"events", "fighters", "champions"}  # pages the organisation switcher applies to
SCOPE_OPTIONS = ["all", *d.ORGS]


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
         "For display and analysis only. Not affiliated with any organisation. Fighter photos: Wikimedia Commons "
         f'(Creative Commons), {d.link("photo credits", d.href("about", credits="1"))}.</div>')


def topbar(view: str, scope: d.Scope) -> d.Scope:
    """Brand and page links, then (on Events, Fighters and Champions) the organisation switcher.

    One organisation at a time, or all; Contender Series is a switch inside the UFC view, not an organisation.
    Fighter, fight and event pages are not filtered (fighters move between promotions), so they show no switcher.
    """
    links = "".join(f'<a class="{"on" if view in views else ""}" href="{d.esc(d.href(target, scope))}" target="_self">'
                    f"{d.esc(label)}</a>" for label, target, views in NAV)
    html(f'<div class="topbar"><a class="brand" href="{d.esc(d.href("events", scope))}" target="_self">'
         f'<span class="mark">◆</span>MMA <span class="accent">Intelligence</span></a><nav class="nav">{links}</nav></div>')
    if view not in SCOPED_VIEWS:
        return scope
    c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
    with c1:
        html('<div class="scope-lab">Organisation</div>')
        org = st.segmented_control("Organisation", SCOPE_OPTIONS, default=scope.org, label_visibility="collapsed",
                                   format_func=lambda k: "All" if k == "all" else d.org_label(k)) or scope.org
    dwcs = scope.dwcs
    if org in ("all", "ufc"):
        with c2:
            dwcs = st.toggle("Include Contender Series", value=scope.dwcs,
                             help="Dana White's Contender Series is UFC's tryout series for prospects. Its events "
                                  "have outlined cards.")
    chosen = d.Scope(org, dwcs)
    if chosen != scope:
        st.query_params.pop("orgs", None)  # old multi-select links
        for name, value in (("org", chosen.params().get("org")), ("dwcs", chosen.params().get("dwcs"))):
            if value is None:
                st.query_params.pop(name, None)
            else:
                st.query_params[name] = value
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


def photos() -> dict[int, dict[str, Any]]:
    """Credited photo per fighter id, from the cached fighter index (no extra statement)."""
    index = load("FIGHTER_INDEX")
    return {int(r["fighter_id"]): r for r in index[index["url"].notna()].to_dict("records")}


def bout_notes(row: pd.Series) -> str:
    """Title, sport and bonus badges for a bout card."""
    notes = [v.title_badge(row.get("title_kind"))]
    if not d.missing(row.get("sport")) and str(row["sport"]) != "mma":
        notes.append(v.badge(str(row["sport"]).replace("-", " ").capitalize()))
    if not d.missing(row.get("bonus")):
        notes.append(v.badge("💰 " + str(row["bonus"])))
    return "".join(notes)


def last_fight_html(row: dict[str, Any] | None, fighter_id: int, scope: d.Scope) -> str:
    """'Last fight: def. Opponent' over a muted 'date · method' line linking to the fight."""
    lf = d.last_fight(row, fighter_id)
    if lf is None:
        return '<span class="dim">No recorded fight</span>'
    lead = d.esc(d.last_fight_lead(lf.result))
    if lf.result == "Loss":
        lead = f'<span class="res-txt-L">{lead}</span>'
    detail = " · ".join(x for x in (lf.date, lf.method) if x and x != d.DASH)
    return (f'Last fight: {lead} {v.fighter_link(lf.opponent_id, lf.opponent_name, scope)}<br>'
            f'<span class="dim">{d.link(detail, d.href("fight", scope, id=int(lf.bout_id)))}</span>')


def bout_link(text: str, bout_id: Any, scope: d.Scope) -> str:
    """A date that links to the fight when the bout is known (awarded or promoted reigns have none)."""
    cell = d.link(text, d.href("fight", scope, id=int(bout_id))) if not d.missing(bout_id) else d.esc(text)
    return f'<span class="nowrap">{cell}</span>'


def images_by_fighter(frame: pd.DataFrame) -> dict[int, dict[str, Any]]:
    return {int(r["fighter_id"]): r for r in frame.to_dict("records") if not d.missing(r.get("fighter_id"))}


def org_heading(org: str, link: str = "") -> str:
    return (f'<div class="org-head" style="--org:{v.ORG_COLOURS.get(org, "#E9B949")}"><span class="o">'
            f'{d.esc(d.org_label(org))}</span>{link}</div>')


# --------------------------------------------------------------------------------------------- events


def page_events(scope: d.Scope) -> None:
    events = events_frame()
    events = events[events["org_key"].isin(scope.keys)]
    html(v.page_head("Events", scope.label,
                     "Every card with full results. Pick an event for the fight card, or a fight for its stats."))
    if events.empty:
        st.info("No events for this organisation.")
        return
    played = events[events["played_bouts"] > 0]
    if not played.empty:
        latest_event_banner(played.iloc[0], scope)

    html(v.section("Event archive"))
    years = sorted({ts.year for ts in events["starts_at"].dropna()}, reverse=True)
    wanted = _int_param("year")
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
    decided = int(shown["decided_bouts"].sum())
    rate = f"{int(shown['finishes'].sum()) / decided:.0%}" if decided else d.DASH
    html(v.stat_tiles([("Events", f"{len(shown):,}"), ("Fights", f"{int(shown['played_bouts'].sum()):,}"),
                       ("Finish rate", rate), ("Title fights", f"{int(shown['title_bouts'].sum()):,}")]))
    st.caption(f"Events in {year}{', filtered' if text.strip() else ''}. Finish rate is KO/TKO and submission wins as "
               "a share of fights with a winner. Cancelled or postponed events are not listed.")
    html(v.event_grid_by_month(shown.to_dict("records"), scope))


def latest_event_banner(e: pd.Series, scope: d.Scope) -> None:
    """The newest event with results in the scope: title, main event result and how the card's fights ended."""
    bouts = load("EVENT_BOUTS", event_id=int(e["event_id"]))
    played = bouts[bouts["outcome"] != "cancelled"].sort_values("ordering")
    if played.empty:
        return
    prefix, headline = v.split_title(e["title_clean"])
    place = ", ".join(str(x) for x in (e["venue_city"], e["venue_country"]) if not d.missing(x))
    main = played.iloc[0]
    h = d.bout_headline(main)
    who = (f'{v.fighter_link(h.first_id, h.first_name, scope)} <span class="muted">def.</span> '
           f'{v.fighter_link(h.second_id, h.second_name, scope)}' if h.connector == "def." else
           f'{v.fighter_link(h.first_id, h.first_name, scope)} <span class="muted">vs</span> '
           f'{v.fighter_link(h.second_id, h.second_name, scope)} {v.badge(h.note)}')
    counts = v.card_method_counts(played)
    rate = v.finish_rate(counts)
    url = d.href("event", scope, id=int(e["event_id"]))
    org = "UFC · Contender Series" if e["org_key"] == "dwcs" else d.org_label(e["org_key"])
    html(f'<div class="banner" style="--org:{v.ORG_COLOURS.get(e["org_key"], "#E9B949")}">'
         f'<div class="eyebrow">Latest results · {d.esc(org)}{" · " + d.esc(prefix) if prefix else ""}</div>'
         f'<div class="h1">{d.esc(headline)}</div>'
         f'<div class="meta"><span>📅 {d.esc(d.fmt_date(e["starts_at"]))}</span>'
         + (f"<span>📍 {d.esc(place)}</span>" if place else "")
         + f'<span>🥊 {len(played)} fights</span>' + (f"<span>⚡ {rate:.0%} finished</span>" if rate is not None else "")
         + f'</div><div class="main-ev"><span class="eyebrow">Main event</span><span class="who">{who}</span>'
         f'{v.method_chip(main.get("method_normalized"), main.get("finish_detail"), main.get("method"))}'
         f'<span class="muted">{d.esc(d.round_time(main.get("end_round"), main.get("end_time")))}</span></div>'
         f'<div style="margin-top:.9rem;max-width:560px">{v.method_bar(counts)}</div>'
         f'<a class="cta" href="{d.esc(url)}" target="_self">Full results ›</a></div>')


SECTION_LABELS = {"main": "Main card", "prelims": "Prelims", "early_prelims": "Early prelims"}


def page_event(scope: d.Scope) -> None:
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
    org = ["UFC", "Contender Series"] if e["org_key"] == "dwcs" else [d.org_label(e["org_key"])]
    tags = org + ([prefix] if prefix else []) + (["PPV"] if d.truthy(e["is_ppv"]) else [])
    html(f'<div class="banner" style="--org:{v.ORG_COLOURS.get(e["org_key"], "#E9B949")}">'
         f'<div class="eyebrow">{d.esc(" · ".join(tags))}</div><div class="h1">{d.esc(headline)}</div>'
         f'<div class="meta"><span>📅 {d.esc(d.fmt_date(e["starts_at"]))}</span>'
         + (f"<span>📍 {d.esc(place)}</span>" if place else "") + "</div></div>")
    bouts = load("EVENT_BOUTS", event_id=int(event_id))
    played = bouts[bouts["outcome"] != "cancelled"]
    if played.empty:
        st.info("The source lists no fights for this event.")
        return
    counts = v.card_method_counts(played)
    rate = v.finish_rate(counts)
    titles = int(played["title_kind"].map(lambda k: bool(d.title_kind_label(k))).sum())
    html(v.stat_tiles([("Fights", len(played)), ("KO/TKO", counts["KO/TKO"]), ("Submissions", counts["Submission"]),
                       ("Decisions", counts["Decision"]), ("Finish rate", f"{rate:.0%}" if rate is not None else d.DASH)]
                      + ([("Title fights", titles)] if titles else [])))
    html(f'<div style="margin:-.3rem 0 .4rem">{v.method_bar(counts, thick=True, legend=False)}</div>')
    for section in ["main", "prelims", "early_prelims"] + sorted(set(played["card_section"].dropna()) - set(SECTION_LABELS)):
        part = played[played["card_section"] == section]
        if part.empty:
            continue
        label = SECTION_LABELS.get(section, str(section).replace("_", " ").capitalize())
        html(v.section(label, f"{len(part)} fight{'s' if len(part) != 1 else ''}"))
        html('<div class="bouts">' + "".join(v.bout_card(b, scope, bout_notes(b)) for _, b in part.iterrows()) + "</div>")
    cancelled = len(bouts) - len(played)
    if cancelled:
        st.caption(f"{cancelled} cancelled fight{'s' if cancelled > 1 else ''} not shown.")
    st.caption("Winners are listed first. Corner colours are not shown on cards.")


# --------------------------------------------------------------------------------------------- fighters


def rankings_frame() -> pd.DataFrame:
    frame = load_optional("RANKINGS")
    return frame if not frame.empty else pd.DataFrame(columns=["org", "division_slug", "rank"])


def division_order(slug: Any) -> tuple[int, int, str]:
    """Pound-for-pound first, then heaviest to lightest, men before women."""
    return (0 if v.is_p4p(slug) else 1, *d.division_rank(slug))


def page_fighters(scope: d.Scope) -> None:
    index = load("FIGHTER_INDEX")
    html(v.page_head("Fighters", scope.label,
                     "Search any fighter by name or nickname, or browse the official rankings."))
    query = st.text_input("Search by name or nickname", value=st.query_params.get("q", ""),
                          placeholder="e.g. Makhachev, Jiri Prochazka, The Eagle")
    if query != st.query_params.get("q", ""):
        if query:
            st.query_params["q"] = query
        else:
            st.query_params.pop("q", None)
    if query.strip():
        found = d.search_fighters(index, query, scope.keys, limit=48)
        if found.empty:
            st.info(f"No fighters match that search in {scope.label if scope.org != 'all' else 'the data'}.")
            return
        html(v.section("Results", f"{len(found)} match{'es' if len(found) != 1 else ''}"
                       + (" (first 48 shown)" if len(found) == 48 else "")))
        rows = found.to_dict("records")
        html('<div class="grid-sm">' + "".join(v.fighter_card(f, scope) for f in rows) + "</div>")
        return

    ranks = rankings_frame()
    if scope.org == "rizin":
        html(v.section("Rankings"))
        st.info("RIZIN does not publish official rankings, so there are none to show. Its latest title fights are on "
                "the Champions page.")
        return
    if scope.org == "all":
        html(v.section("Pound-for-pound", "the best fighters in each organisation, regardless of weight"))
        p4p = ranks[ranks["division_slug"].map(v.is_p4p)] if not ranks.empty else ranks
        cards = [v.ranking_card(part, scope, top=10, title=f"{d.org_label(org)} · {v.division_title(slug)}")
                 for (org, slug), part in sorted(p4p.groupby(["org", "division_slug"]),
                                                 key=lambda kv: (d.ORGS.index(kv[0][0]), kv[0][1]))]
        if not cards:
            st.info("Rankings are not available right now.")
            return
        html('<div class="grid-sm">' + "".join(cards) + "</div>")
        st.caption("Official boards from UFCalendar (UFC: the media panel published on ufc.com). RIZIN has none. "
                   "Pick an organisation above for every division.")
        return

    board = ranks[ranks["org"] == scope.org] if not ranks.empty else ranks
    when = d.fmt_date(board["snapshot_date"].max()) if not board.empty else ""
    html(v.section(f"{d.org_label(scope.org)} rankings", f"official board of {when}" if when else ""))
    if board.empty:
        st.info("Rankings are not available right now.")
        return
    groups = sorted(board.groupby("division_slug"), key=lambda kv: division_order(kv[0]))
    html('<div class="grid-sm">' + "".join(v.ranking_card(part, scope) for _, part in groups) + "</div>")
    st.caption("Champion first (C), then the top contenders; open a card for the rest. Arrows show movement since the "
               "previous board. Names without a link are ranked fighters the data cannot match to a profile.")


# --------------------------------------------------------------------------------------------- fighter and fight


def page_fighter(scope: d.Scope) -> None:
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
    summary = d.dataset_summary(history, fid)
    c = summary["counts"]
    reigns = reigns_frame()
    reigns = reigns[reigns["fighter_id"] == fid].sort_values("won_on", ascending=False)

    held = reigns[reigns["is_current"]]
    belts = "".join(v.badge(f"🏆 UFC {d.division_label(r['division_slug'])} {d.belt_label(r['belt']).lower()}",
                            "badge badge-champ") for _, r in held.iterrows())
    board = load_optional("BOARD_CHAMPIONS")
    if not board.empty:
        for _, r in board[(board["fighter_id"] == fid) & (board["org"] != "ufc")].iterrows():
            belts += v.badge(f"🏆 {d.org_label(r['org'])} {d.division_label(r['division_slug'])} champion", "badge badge-champ")
    ranks = rankings_frame()
    if not ranks.empty and "fighter_id" in ranks:
        for _, r in ranks[(ranks["fighter_id"] == fid) & (ranks["rank"] > 0)].sort_values("rank").iterrows():
            belts += v.badge(f"#{int(r['rank'])} {d.org_label(r['org'])} {v.division_title(r['division_slug'])}",
                             "badge badge-title")
    latest_class = d.tidy_weight_class(history["weight_class"].iloc[0]) if not history.empty else d.DASH
    eyebrow = " · ".join(x for x in (v.flag_html(f["country_code"]) + d.esc(f["country_code"], ""),
                                     d.esc(latest_class) if latest_class != d.DASH else "",
                                     d.esc(f["team"], "")) if x)
    age = d.age_years(f["dob"], date.today())
    tiles = [("Age", age if age is not None else "Unknown"), ("Height", d.fmt_cm(f["height_cm"])),
             ("Reach", d.fmt_cm(f["reach_cm"])), ("Stance", f["stance"] if not d.missing(f["stance"]) else d.DASH)]
    form = [d.fighter_result(b["outcome"], b["winner_fighter_id"], fid) for _, b in history.iterrows()]
    html(v.fighter_hero(f, image, eyebrow=eyebrow, belts=belts, tiles=tiles, form=form))
    if not d.missing(f["birthplace"]):
        st.caption(f"Born in {f['birthplace']}.")

    html(v.section("Record"))
    html('<div class="cols-2" style="grid-template-columns:repeat(auto-fit,minmax(240px,1fr))">'
         + v.record_card("Pro MMA (all promotions)", f["pro_mma_wins"], f["pro_mma_losses"], f["pro_mma_draws"], f["pro_mma_no_contests"])
         + v.record_card("UFC", f["ufc_wins"], f["ufc_losses"], f["ufc_draws"], f["ufc_no_contests"])
         + v.record_card("In this app's data", c["Win"], c["Loss"], c["Draw"], c["No contest"]) + "</div>")
    st.caption("Pro MMA and UFC records come from the source's fighter profile and can include fights outside "
               "this app. The last figure counts only the fights listed below (UFC, Contender Series, PFL, OKTAGON "
               "and RIZIN).")
    others = load("FIGHTER_RECORDS", fighter_id=fid)
    others = others[~others["record_type"].isin(["pro_mma", "ufc"])]
    if not others.empty:
        with st.expander("Other records (amateur, kickboxing, grappling …)"):
            rows = [[d.esc(str(r["record_type"]).replace("_", " ").capitalize()),
                     d.fmt_record(r["wins"], r["losses"], r["draws"], r["no_contests"])] for _, r in others.iterrows()]
            html(d.html_table(["Record type", "W-L-D"], rows))

    if c["Win"] or c["Loss"]:
        html(v.section("How the fights end"))
        html(f'<div class="cols-2"><div class="card"><h4>Wins · {c["Win"]}</h4>{v.method_breakdown(summary["win_methods"])}</div>'
             f'<div class="card"><h4>Losses · {c["Loss"]}</h4>{v.method_breakdown(summary["loss_methods"])}</div></div>')

    if not reigns.empty:
        html(v.section("Title history", "UFC"))
        html('<div class="grid-sm">' + "".join(v.belt_card(r, scope) for _, r in reigns.iterrows()) + "</div>")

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

    html(v.section("Fight history", f"{len(history)} fight{'s' if len(history) != 1 else ''}"))
    if history.empty:
        st.info("No fights recorded.")
    else:
        html('<div class="hist">' + "".join(v.history_row(b, fid, scope) for _, b in history.iterrows()) + "</div>")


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


def page_fight(scope: d.Scope) -> None:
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

    key = d.org_key(b["org"], b["is_contender_series"])
    org = "UFC · Contender Series" if key == "dwcs" else d.org_label(key)
    centre = (f'<div class="centre"><div class="eyebrow">{d.esc(org)} · {d.esc(d.fmt_date(b["event_starts_at"]))}</div>'
              f'<div class="def">{"def." if decided else d.esc(h.note or "vs")}</div>'
              f'{v.method_chip(b["method_normalized"], b["finish_detail"], b["method"])}'
              f'<div class="rt">{d.esc(d.round_time(b["end_round"], b["end_time"]))}</div>'
              + (f'<div class="small">of {int(b["scheduled_rounds"])} scheduled rounds</div>' if not d.missing(b["scheduled_rounds"]) else "")
              + f'<div class="small">{d.esc(d.tidy_weight_class(b["weight_class"]))}</div>{v.title_badge(b["title_kind"])}</div>')
    html(f'<div class="tape">'
         f'{v.corner_card(h.first_id, h.first_name, first or None, first.get("country_code"), scope, "WIN" if decided else "")}'
         f'{centre}{v.corner_card(h.second_id, h.second_name, second or None, second.get("country_code"), scope, lose=decided)}</div>')
    when = b["event_starts_at"]
    ages = [d.age_years(p.get("dob"), pd.Timestamp(when).date()) if p and not d.missing(when) else None for p in (first, second)]
    html(v.tale_of_tape([str(ages[0]) if ages[0] else d.DASH, d.fmt_cm(first.get("height_cm")), d.fmt_cm(first.get("reach_cm")),
                         d.DASH if d.missing(first.get("stance")) else str(first["stance"])],
                        [str(ages[1]) if ages[1] else d.DASH, d.fmt_cm(second.get("height_cm")), d.fmt_cm(second.get("reach_cm")),
                         d.DASH if d.missing(second.get("stance")) else str(second["stance"])],
                        ["Age at fight", "Height", "Reach", "Stance"]))
    st.caption(d.order_note(h, b["corner_reliable"]) + " Height, reach and stance are from the current profile.")

    facts = [("Event", d.link(b["event_title"], d.href("event", scope, id=int(b["event_id"])))),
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


# --------------------------------------------------------------------------------------------- champions


def ufc_champion_cards(scope: d.Scope, current: pd.DataFrame, pics: dict[int, dict[str, Any]],
                       last_fights: dict[int, Any]) -> None:
    for title, part in (("Men's divisions", current[~current["division_slug"].map(d.is_womens)]),
                        ("Women's divisions", current[current["division_slug"].map(d.is_womens)])):
        if part.empty:
            continue
        ufc = d.Scope("ufc", scope.dwcs)
        cards = [v.champion_card(r, pics.get(int(r["fighter_id"])),
                                 last_fight_html(last_fights.get(int(r["fighter_id"])), int(r["fighter_id"]), scope), scope,
                                 d.href("champions", ufc, division=r["division_slug"], sort=st.query_params.get("sort"),
                                        dir=st.query_params.get("dir")))
                 for _, r in part.iterrows()]
        html(f'<div class="month">{d.esc(title)}</div><div class="grid-sm">{"".join(cards)}</div>')


def board_champion_cards(org: str, board: pd.DataFrame, scope: d.Scope, pics: dict[int, dict[str, Any]],
                         last_fights: dict[int, Any]) -> bool:
    """Champions from an official board (OKTAGON); False when the board has none for this org."""
    rows = board[board["org"] == org] if not board.empty else board
    if rows.empty:
        return False
    rows = rows.assign(_r=rows["division_slug"].map(d.division_rank)).sort_values("_r")
    when = d.fmt_date(rows["snapshot_date"].max())
    cards = [v.champion_card(r, pics.get(int(r["fighter_id"])) if not d.missing(r["fighter_id"]) else None,
                             last_fight_html(last_fights.get(int(r["fighter_id"])), int(r["fighter_id"]), scope)
                             if not d.missing(r["fighter_id"]) else "", scope)
             for _, r in rows.iterrows()]
    html(f'<div class="grid-sm">{"".join(cards)}</div>')
    st.caption(f"Current champions from {d.org_label(org)}'s official board of {when}.")
    return True


def latest_title_fight_cards(org: str, scope: d.Scope, pics: dict[int, dict[str, Any]]) -> pd.DataFrame:
    """The most recent title fight in each division, led by its winner. Returns the recent title fights."""
    recent = load("RECENT_TITLE_FIGHTS", org=org)
    if recent.empty:
        st.info(f"No recent {d.org_label(org)} title fights in the data.")
        return recent
    latest = recent.drop_duplicates("division_slug").assign(_r=lambda x: x["division_slug"].map(d.division_rank)).sort_values("_r")
    cards = []
    for _, r in latest.iterrows():
        h = d.bout_headline(r)
        cards.append(v.title_fight_card(r, pics.get(int(h.first_id)) if not d.missing(h.first_id) else None, scope))
    html(f'<div class="grid-sm">{"".join(cards)}</div>')
    return recent


def page_champions(scope: d.Scope) -> None:
    subs = {"all": "Current belt holders in every organisation. PFL and RIZIN publish no current champions in the "
                   "source, so their latest title fights are shown instead.",
            "ufc": "Current belt holders, every reign by division and the longest reigns.",
            "oktagon": "Current champions from OKTAGON's official board, and its recent title fights.",
            "pfl": "PFL publishes no current champions in the source, so here are its latest title fights.",
            "rizin": "RIZIN publishes no current champions in the source, so here are its latest title fights."}
    html(v.page_head("Champions", scope.label, subs[scope.org]))
    pics = photos()
    last_fights = {int(r["champion_id"]): r for r in load("CHAMPION_LAST_FIGHTS").to_dict("records")}
    board = load_optional("BOARD_CHAMPIONS")

    if scope.org == "all":
        reigns = reigns_frame()
        current = d.current_champions(reigns)
        html(org_heading("ufc", d.link("Full UFC title history ›", d.href("champions", d.Scope("ufc", scope.dwcs)))))
        ufc_champion_cards(scope, current, pics, last_fights)
        html(org_heading("oktagon"))
        if not board_champion_cards("oktagon", board, scope, pics, last_fights):
            st.info("OKTAGON's champions board is not available right now.")
        for org in ("pfl", "rizin"):
            html(org_heading(org, '<span class="muted" style="font-size:.82rem">latest title fight in each division</span>'))
            latest_title_fight_cards(org, scope, pics)
        return

    if scope.org == "ufc":
        page_ufc_champions(scope, pics, last_fights)
        return

    if scope.org == "oktagon":
        html(v.section("Current champions"))
        if not board_champion_cards("oktagon", board, scope, pics, last_fights):
            st.info("OKTAGON's champions board is not available right now.")
    else:
        html(v.section("Latest title fight in each division"))
        st.caption(f"The source does not publish current {d.org_label(scope.org)} champions, and vacated or stripped "
                   "titles are not recorded, so the winner of the latest title fight is not always today's champion.")
    recent = latest_title_fight_cards(scope.org, scope, pics) if scope.org != "oktagon" else load(
        "RECENT_TITLE_FIGHTS", org=scope.org)
    if not recent.empty:
        html(v.section("Recent title fights", f"last {min(len(recent), 12)}"))
        html('<div class="bouts">' + "".join(v.bout_card(b, scope, bout_notes(b)) for _, b in recent.head(12).iterrows())
             + "</div>")


def page_ufc_champions(scope: d.Scope, pics: dict[int, dict[str, Any]], last_fights: dict[int, Any]) -> None:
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
    ufc_champion_cards(scope, current, pics, last_fights)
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
    html(f'<div class="card">{v.reign_timeline(lineage, date.today(), scope)}</div>')
    st.caption("Each block is one reign on a time axis; hover for dates, click for the champion. The outlined block "
               "is the current champion.")
    rows = [[v.fighter_link(r["fighter_id"], r["fighter_name"], scope) + (" " + v.badge("Interim") if r["belt"] == "interim" else ""),
             bout_link(d.fmt_date(r["won_on"]), r["won_bout_id"], scope),
             d.esc(d.won_how_label(r["won_how"])),
             bout_link(d.fmt_date(r["ended_on"]), r["ended_bout_id"], scope) if not r["is_current"] else v.badge("Current", "badge badge-title"),
             f'<span class="nowrap">{d.fmt_days(r["days"])}</span>', d.defences_text(r["defences"]),
             d.esc(d.end_reason_label(r["end_reason"]))] for _, r in lineage.iterrows()]
    with st.expander(f"All {len(lineage)} {d.division_label(division)} reigns as a table"):
        html(d.html_table(["Champion", "Won", "How won", "Ended", "Length", "Defences", "How it ended"], rows))
        st.caption("Newest first. Dates link to the fight where the title changed hands. Length counts days from "
                   "winning the belt to losing or giving it up, or to today for a current champion.")

    html(v.section("Longest reigns", "undisputed, all divisions"))
    html(f'<div class="card">{v.longest_reign_bars(d.longest_reigns(reigns, date.today(), limit=10), scope)}</div>')


# --------------------------------------------------------------------------------------------- about


def page_about() -> None:
    html(v.page_head("About the data", "Sources and caveats"))
    st.markdown(f"""
Fighter profiles, events, results, round statistics, official rankings and champions for **UFC**, **PFL**,
**OKTAGON** and **RIZIN**, from the
<a href="{d.UFCALENDAR_URL}" target="_blank" rel="noopener">UFCalendar</a> fight API. The data is refreshed every
few days and is shown here for display and analysis only.

**How the app is organised**
- **Organisation switcher.** Events, Fighters and Champions show one organisation at a time, or all of them.
  Fighter and fight pages always show a fighter's whole career, since fighters move between promotions.
- **Contender Series** (Dana White's Contender Series) is UFC's tryout series for prospects, not an
  organisation. It is part of the UFC view, its events have outlined cards, and it can be switched off.

**Things to know**
- **Rankings** are the official boards (UFC: the media panel published on ufc.com). RIZIN publishes none.
- **Champions.** UFC champions and reigns are built from title fights plus a curated list of vacated and stripped
  titles. OKTAGON's champions come from its official board. The source publishes no current PFL or RIZIN
  champions, so the app shows their latest title fights instead.
- **Corners.** In parts of the source data the first-listed fighter is simply the winner (UFC before 2010,
  PFL and RIZIN throughout, OKTAGON before 2019), so the app lists winners first and does not show corner colours.
  On fight pages the winner's side is gold.
- **Round statistics** are missing for about 6% of fights, mostly early UFC events and the first years of the
  smaller organisations.
- **Records.** A fighter's pro MMA and UFC records come from the source's profile and can include fights outside
  this app. The "in this app's data" record counts only the fights listed on the fighter's page.
- **Career averages** are as published by the source. The bars compare a fighter with everyone who has at least
  {q.STAT_PERCENTILE_MIN_BOUTS} bouts of stats, so they show how a fighter ranks, not how good they are.
- **Photos** are Creative Commons images from Wikimedia Commons. Each photographer is credited in the list below
  (and when you hover over a photo). Fighters without a photo show their initials.
- **Missing details.** Some fighters have no date of birth, reach or stance; these show as a dash or "Unknown".
- **Cancelled events** are not listed, and cancelled fights are left off fight cards.

This is a personal, non-commercial learning project and is not affiliated with any organisation.
""", unsafe_allow_html=True)
    index = load("FIGHTER_INDEX")
    pics = index[index["url"].notna()].to_dict("records")
    html(v.section("Photo credits", f"{len(pics)} photos"))
    st.caption("Fighter photos are from Wikimedia Commons under the licences listed. Thank you to the photographers.")
    with st.expander(f"Show all {len(pics)} photo credits", expanded=st.query_params.get("credits") == "1"):
        html(v.credits_table(pics, d.ALL))


# --------------------------------------------------------------------------------------------- main


def main() -> None:
    html(css())
    view = st.query_params.get("view", "events")
    scope = d.parse_scope(st.query_params.get("org"), st.query_params.get("dwcs"), st.query_params.get("orgs"))
    scope = topbar(view, scope)
    pages = {"events": page_events, "event": page_event, "fighters": page_fighters, "fighter": page_fighter,
             "fight": page_fight, "champions": page_champions}
    if view == "about":
        page_about()
    else:
        pages.get(view, page_events)(scope)
    footer()


main()
