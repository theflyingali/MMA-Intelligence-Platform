"""Visual building blocks for the dashboard: pure functions that return HTML strings (styles in `style.css`).

No Streamlit and no I/O, so every component is unit tested (`tests/test_app_visuals.py`). Inputs are raw values;
all text is escaped here. Output is a single line, because Streamlit's Markdown renderer turns blank lines and
indented lines inside HTML into paragraphs and code blocks.

Rules carried over from `display.py`: winners first, no corner colours (the winner's side is gold, the other side
slate, never red or blue), photos only with their credit, and nulls shown as a dash.
"""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

import pandas as pd

try:  # inside the app, `app/` is on sys.path; in tests the package import is used
    import display as d
except ImportError:  # pragma: no cover - exercised by the test import path
    from app import display as d

METHOD_CSS = {"KO/TKO": "m-ko", "Submission": "m-sub", "Decision": "m-dec", "Other": "m-oth"}
METHOD_COLOURS = {"KO/TKO": "var(--ko)", "Submission": "var(--sub)", "Decision": "var(--dec)", "Other": "var(--oth)"}
ORG_COLOURS = {"ufc": "#E5484D", "dwcs": "#F5A524", "pfl": "#4C8DFF", "oktagon": "#F5D90A", "rizin": "#E879F9"}
RESULT_CODES = {"Win": "W", "Loss": "L", "Draw": "D", "No contest": "N", "Unknown": "U", "Cancelled": "U"}
GOLD_SHADES = ("g0", "g1", "g2")


def _a(text: Any, url: str, css: str = "") -> str:
    cls = f' class="{css}"' if css else ""
    return f'<a{cls} href="{d.esc(url)}" target="_self">{d.esc(text)}</a>'


def fighter_link(fighter_id: Any, name: Any, scope: d.Scope) -> str:
    """Name linked to the profile, or plain text when the fighter id is unknown."""
    return _a(name, d.href("fighter", scope, id=int(fighter_id))) if not d.missing(fighter_id) else d.esc(name)


# ------------------------------------------------------------------------------------------- small pieces


def flag(country_code: Any) -> str:
    """Regional-indicator flag emoji for an ISO alpha-2 code ('BR' -> Brazil's flag); '' when unknown."""
    if d.missing(country_code):
        return ""
    code = str(country_code).strip().upper()
    if len(code) != 2 or not code.isascii() or not code.isalpha():
        return ""
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code)


def flag_html(country_code: Any) -> str:
    emoji = flag(country_code)
    return f'<span class="flag" title="{d.esc(country_code)}">{emoji}</span>' if emoji else ""


def hue(text: Any) -> int:
    """A stable hue (0-359) per name, so a fighter's initials avatar keeps its colour."""
    return int(hashlib.md5(str(text or "").encode("utf-8")).hexdigest()[:6], 16) % 360


def method_group(method_normalized: Any) -> str:
    """'KO/TKO', 'Submission', 'Decision' or 'Other' (draws, no contests, DQ, unknown)."""
    return d.METHOD_GROUPS.get("" if d.missing(method_normalized) else str(method_normalized), "Other")


def method_detail(method_normalized: Any, finish_detail: Any = None, method: Any = None) -> str:
    """The part of the method label after the chip text: 'Punches' for 'KO/TKO (Punches)', '' when none."""
    label = d.method_label(method_normalized, None, method)
    full = d.method_label(method_normalized, finish_detail, method)
    return full[len(label):].strip(" ()") if full.startswith(label) else ""


def method_chip(method_normalized: Any, finish_detail: Any = None, method: Any = None) -> str:
    """Coloured chip with the method; the finish detail (e.g. 'Punches') follows as plain text."""
    label = d.method_label(method_normalized, None, method)
    detail = method_detail(method_normalized, finish_detail, method)
    css = METHOD_CSS[method_group(method_normalized)]
    chip = f'<span class="chip {css}">{d.esc(label)}</span>'
    return chip + (f' <span class="dim">{d.esc(detail)}</span>' if detail else "")


def result_badge(result: str) -> str:
    """Square W / L / D / N badge, with the full word as a tooltip."""
    code = RESULT_CODES.get(result, "U")
    return f'<span class="res res-{code}" title="{d.esc(result)}">{code}</span>'


def badge(text: Any, css: str = "badge") -> str:
    return f'<span class="{css}">{d.esc(text)}</span>'


def title_badge(title_kind: Any) -> str:
    label = d.title_kind_label(title_kind)
    return badge("🏆 " + label, "badge badge-title") if label else ""


def section(title: str, note: str = "") -> str:
    """Section heading with a rule; `note` is a short muted aside."""
    return f'<div class="sect">{d.esc(title)}{f" <small>{d.esc(note)}</small>" if note else ""}</div>'


def page_head(title: str, eyebrow: str = "", sub: str = "") -> str:
    parts = [f'<div class="eyebrow">{d.esc(eyebrow)}</div>' if eyebrow else "", f'<div class="h1">{d.esc(title)}</div>',
             f'<div class="sub">{d.esc(sub)}</div>' if sub else ""]
    return f'<div class="page-head">{"".join(parts)}</div>'


def stat_tiles(items: Iterable[tuple[str, Any]], css: str = "stat") -> str:
    """Row of big-number tiles: [(label, value)]. Values are escaped."""
    return '<div class="stats-row">' + "".join(
        f'<div class="{css}"><b>{d.esc(v)}</b><span>{d.esc(k)}</span></div>' for k, v in items) + "</div>"


# ------------------------------------------------------------------------------------------- bars


def stacked_bar(parts: Sequence[tuple[str, int, str]], thick: bool = False, legend: bool = True) -> str:
    """Proportional bar: parts are (label, count, css colour). Zero counts are skipped; empty input gives ''."""
    total = sum(max(int(n), 0) for _, n, _ in parts)
    if total <= 0:
        return ""
    spans = "".join(f'<span style="width:{n / total * 100:.2f}%;background:{c}" title="{d.esc(k)}: {n}"></span>'
                    for k, n, c in parts if n > 0)
    keys = "".join(f'<span><i style="background:{c}"></i>{d.esc(k)} <b>{n}</b></span>' for k, n, c in parts if n > 0)
    bar = f'<div class="sbar{" thick" if thick else ""}">{spans}</div>'
    return bar + (f'<div class="legend">{keys}</div>' if legend else "")


def method_bar(counts: Mapping[str, int], thick: bool = False, legend: bool = True) -> str:
    """Stacked bar of KO/TKO, Submission, Decision and Other counts."""
    return stacked_bar([(k, int(counts.get(k, 0)), METHOD_COLOURS[k]) for k in METHOD_COLOURS], thick, legend)


def record_bar(wins: Any, losses: Any, draws: Any = None, no_contests: Any = None) -> str:
    vals = [0 if d.missing(v) else int(v) for v in (wins, losses, draws, no_contests)]
    return stacked_bar([("Wins", vals[0], "var(--win)"), ("Losses", vals[1], "var(--loss)"),
                        ("Draws", vals[2], "var(--even)"), ("No contests", vals[3], "var(--slate)")], legend=False)


def hbars(rows: Sequence[tuple[str, str, float, str]]) -> str:
    """Labelled horizontal bars: (label HTML, value text, fraction 0-1, css colour). Labels must be escaped HTML."""
    out = []
    for label, value, frac, colour in rows:
        pct = max(0.0, min(1.0, float(frac))) * 100
        out.append(f'<div class="hbar"><div class="top"><span>{label}</span><b>{d.esc(value)}</b></div>'
                   f'<div class="track"><div class="fill" style="width:{pct:.1f}%;--c:{colour}"></div></div></div>')
    return f'<div class="hbars">{"".join(out)}</div>'


def method_breakdown(counts: Mapping[str, int]) -> str:
    """One bar per method, scaled to the total, with counts and shares."""
    total = sum(int(v) for v in counts.values())
    if total <= 0:
        return '<div class="muted">None in the selected organisations.</div>'
    rows = [(d.esc(k), f"{int(counts.get(k, 0))}  ·  {int(counts.get(k, 0)) / total:.0%}", int(counts.get(k, 0)) / total,
             METHOD_COLOURS[k]) for k in METHOD_COLOURS if counts.get(k, 0) or k != "Other"]
    return hbars(rows)


def form_guide(results: Sequence[str], n: int = 5) -> str:
    """Last `n` results as badges, newest first; '' when there are none."""
    shown = list(results)[:n]
    if not shown:
        return ""
    return '<div class="form"><span class="lbl2">Last ' + str(len(shown)) + "</span>" + "".join(
        result_badge(r) for r in shown) + "</div>"


# ------------------------------------------------------------------------------------------- avatars


def _safe_url(value: Any) -> str | None:
    text = "" if d.missing(value) else str(value).strip()
    return text if text.startswith("https://") else None


def css_url(url: str) -> str:
    """Percent-encode the characters that could end a CSS url('...') early."""
    return "".join({"'": "%27", '"': "%22", "(": "%28", ")": "%29", "\\": "%5C", " ": "%20"}.get(c, c) for c in url)


def has_credited_photo(image: Mapping[str, Any] | None) -> bool:
    """A photo may be shown only with an https URL, the photographer and the licence (CC terms)."""
    if image is None:
        return False
    return bool(_safe_url(image.get("url")) and not d.missing(image.get("artist"))
                and not d.missing(image.get("license")))


def photo_credit(image: Mapping[str, Any]) -> str:
    licence_url, source = _safe_url(image.get("license_url")), _safe_url(image.get("source_page"))
    lic = (f'<a href="{d.esc(licence_url)}" target="_blank" rel="noopener">{d.esc(image["license"])}</a>'
           if licence_url else d.esc(image["license"]))
    via = f', via <a href="{d.esc(source)}" target="_blank" rel="noopener">Wikimedia Commons</a>' if source else ""
    return f'<div class="credit">Photo: {d.esc(image["artist"])}, {lic}{via}</div>'


def avatar(image: Mapping[str, Any] | None, name: Any, size: str = "md", credit: bool = True) -> str:
    """Round (or, for 'xl', rounded-square) avatar: the photo over coloured initials.

    The photo is a CSS background over the initials (the wrapper carries the accessible label), so if it fails to
    load the initials show instead of a broken-image icon. Without a full credit, only the initials are shown. `credit=False` is for
    callers that print the credit elsewhere; it must never be used to show a photo without one.
    """
    shown = has_credited_photo(image)
    label = f"Photo of {d.esc(name)}" if shown else f"No photo of {d.esc(name)}"
    inner = f'<span class="ini">{d.esc(d.initials(name))}</span>'
    if shown:
        inner += f'<span class="pic" style="background-image:url(\'{d.esc(css_url(image["url"]))}\')"></span>'
    fig = f'<figure class="av av-{size}" role="img" aria-label="{label}" style="--h:{hue(name)}">{inner}</figure>'
    return fig + (photo_credit(image) if credit and has_credited_photo(image) else "")


# ------------------------------------------------------------------------------------------- events


def split_title(title: Any) -> tuple[str, str]:
    """'UFC 334: Gane vs Hokit' -> ('UFC 334', 'Gane vs Hokit'); no colon -> ('', title)."""
    text = "" if d.missing(title) else str(title)
    prefix, sep, rest = text.partition(":")
    return (prefix.strip(), rest.strip()) if sep and rest.strip() else ("", text.strip())


def event_card(event: Mapping[str, Any], scope: d.Scope) -> str:
    """Clickable card: date block, organisation, title, place and the number of fights.

    Contender Series (UFC's development series, not an organisation) gets an outlined card and a 'Series' tag.
    """
    ts = pd.Timestamp(event["starts_at"]) if not d.missing(event.get("starts_at")) else None
    key = str(event.get("org_key") or "")
    series = key == "dwcs"
    prefix, headline = split_title(event.get("title_clean"))
    place = ", ".join(str(x) for x in (event.get("venue_city"), event.get("venue_country")) if not d.missing(x))
    tags = (["UFC", "Contender Series"] if series else [d.org_label(key)]) + (["PPV"] if d.truthy(event.get("is_ppv")) else [])
    bouts = 0 if d.missing(event.get("played_bouts")) else int(event["played_bouts"])
    titles = 0 if d.missing(event.get("title_bouts")) else int(event["title_bouts"])
    date_block = (f'<div class="edate"><span class="d">{ts.day}</span><span class="m">{ts.strftime("%b")}</span></div>'
                  if ts is not None else '<div class="edate"><span class="d">?</span></div>')
    body = (f'<div class="ebody"><div class="eorg">{d.esc(" · ".join(tags))}'
            + (' <span class="tag-series">Series</span>' if series else "") + "</div>"
            + (f'<div class="eprefix">{d.esc(prefix)}</div>' if prefix else "")
            + f'<div class="etitle">{d.esc(headline)}</div>'
            + (f'<div class="eplace">📍 {d.esc(place)}</div>' if place else "")
            + (f'<div class="eplace">🏆 {titles} title fight{"s" if titles != 1 else ""}</div>' if titles else "")
            + ('<div class="eplace">No fights listed</div>' if bouts == 0 else "") + "</div>")
    count = f'<div class="ebouts"><b>{bouts}</b><span>fights</span></div>' if bouts else ""
    url = d.href("event", scope, id=int(event["event_id"]))
    css = "ecard series" if series else "ecard"
    return (f'<a class="{css}" href="{d.esc(url)}" target="_self" style="--org:{ORG_COLOURS.get(key, "#8B949E")}">'
            f"{date_block}{body}{count}</a>")


def event_grid_by_month(events: Iterable[Mapping[str, Any]], scope: d.Scope) -> str:
    """Event cards under month headings, in the order given (newest first)."""
    out, current = [], None
    for e in events:
        month = pd.Timestamp(e["starts_at"]).strftime("%B %Y") if not d.missing(e.get("starts_at")) else "Date unknown"
        if month != current:
            if current is not None:
                out.append("</div>")
            out.append(f'<div class="month">{d.esc(month)}</div><div class="grid">')
            current = month
        out.append(event_card(e, scope))
    if current is not None:
        out.append("</div>")
    return "".join(out)


def card_method_counts(bouts: pd.DataFrame) -> dict[str, int]:
    """How the decided bouts on a card ended, by method group (draws and no contests are not counted)."""
    counts = dict.fromkeys(METHOD_COLOURS, 0)
    for _, b in bouts.iterrows():
        if str(b.get("outcome")) in {"a_win", "b_win"}:
            counts[method_group(b.get("method_normalized"))] += 1
    return counts


def finish_rate(counts: Mapping[str, int]) -> float | None:
    total = sum(counts.values())
    return None if total == 0 else (counts.get("KO/TKO", 0) + counts.get("Submission", 0)) / total


def bout_card(row: Mapping[str, Any], scope: d.Scope, notes: str = "") -> str:
    """One bout: winner (gold W) def. loser (dimmed), then method chip, round, weight class and notes.

    Undecided bouts keep the listed order with the result in the middle (see `display.bout_headline`).
    `notes` is extra escaped HTML (title, sport and bonus badges).
    """
    h = d.bout_headline(row)
    decided = h.connector == "def."
    first = f'{result_badge("Win") if decided else ""}{fighter_link(h.first_id, h.first_name, scope)}'
    second = fighter_link(h.second_id, h.second_name, scope)
    middle = '<div class="vs">def.</div>' if decided else f'<div class="vs note">{d.esc(h.note or "vs")}</div>'
    matchup = (f'<div class="matchup"><div class="side">{first}</div>{middle}'
               f'<div class="side right{" lose" if decided else ""}">{second}</div></div>')
    meta = [method_chip(row.get("method_normalized"), row.get("finish_detail"), row.get("method")),
            f'<span class="nowrap">{d.esc(d.round_time(row.get("end_round"), row.get("end_time")))}</span>',
            f'<span class="dim">{d.esc(d.tidy_weight_class(row.get("weight_class")))}</span>', notes]
    stats = "Fight stats ›" if d.truthy(row.get("has_round_stats", True)) else "Details ›"
    meta.append(f'<span class="more">{_a(stats, d.href("fight", scope, id=int(row["bout_id"])))}</span>')
    title = " is-title" if d.title_kind_label(row.get("title_kind")) else ""
    return f'<div class="bout{title}">{matchup}<div class="bmeta">{"".join(m for m in meta if m)}</div></div>'


# ------------------------------------------------------------------------------------------- fighter


def parse_quantiles(value: Any) -> list[float]:
    """Quantile array from the warehouse (a JSON string in JSON_ARRAY results, or a list), sorted, nulls dropped."""
    if not isinstance(value, (list, tuple)) and d.missing(value):
        return []
    items = value
    if isinstance(value, str):
        try:
            items = json.loads(value)
        except ValueError:
            return []
    try:
        return sorted(float(x) for x in items if x is not None)
    except (TypeError, ValueError):
        return []


def percentile(value: Any, quantiles: Sequence[float], higher_is_better: bool = True) -> int | None:
    """Share of fighters (0-100) this value beats, from the stat's quantiles. None when unknown."""
    if d.missing(value) or not quantiles:
        return None
    share = bisect_right(list(quantiles), float(value)) / len(quantiles)
    pct = share if higher_is_better else 1 - share
    return int(round(max(0.0, min(1.0, pct)) * 100))


@dataclass(frozen=True)
class StatSpec:
    column: str
    label: str
    kind: str  # 'rate' (per minute or per 15 minutes) or 'pct' (stored as a fraction)
    higher_is_better: bool = True


STRIKING = (StatSpec("slpm", "Significant strikes landed / min", "rate"),
            StatSpec("str_acc", "Striking accuracy", "pct"),
            StatSpec("sapm", "Significant strikes absorbed / min", "rate", higher_is_better=False),
            StatSpec("str_def", "Strike defence", "pct"))
GRAPPLING = (StatSpec("td_avg", "Takedowns / 15 min", "rate"),
             StatSpec("td_acc", "Takedown accuracy", "pct"),
             StatSpec("td_def", "Takedown defence", "pct"),
             StatSpec("sub_avg", "Submission attempts / 15 min", "rate"))
STAT_COLUMNS = tuple(s.column for s in STRIKING + GRAPPLING)


def meter(spec: StatSpec, value: Any, pct: int | None) -> str:
    """Stat with a bar filled to its percentile among comparable fighters (a mark at the median)."""
    text = d.fmt_pct(value) if spec.kind == "pct" else d.fmt_number(value)
    if pct is None:
        bar, note = "", ('<div class="pct">Not enough fights to compare</div>' if not d.missing(value) else "")
    else:
        bar = f'<div class="track"><div class="fill" style="width:{max(pct, 2)}%"></div><div class="mid"></div></div>'
        verb = "Better than" if spec.higher_is_better else "Absorbs less than"
        note = f'<div class="pct">{verb} {pct}% of fighters</div>'
    return (f'<div class="meter"><div class="top"><span class="lab">{d.esc(spec.label)}</span>'
            f'<span class="v">{d.esc(text)}</span></div>{bar}{note}</div>')


def meters_card(title: str, specs: Sequence[StatSpec], values: Mapping[str, Any],
                quantiles: Mapping[str, Sequence[float]], comparable: bool) -> str:
    rows = "".join(meter(s, values.get(s.column),
                         percentile(values.get(s.column), quantiles.get(s.column, []), s.higher_is_better)
                         if comparable else None) for s in specs)
    return f'<div class="card"><h4>{d.esc(title)}</h4>{rows}</div>'


def record_figure(wins: Any, losses: Any, draws: Any, no_contests: Any = None) -> str:
    """Big '29-1-0' with wins green and losses red; a dash when the record is unknown."""
    if all(d.missing(v) for v in (wins, losses, draws)):
        return f'<div class="big">{d.DASH}</div>'
    w, l, dr = (0 if d.missing(v) else int(v) for v in (wins, losses, draws))
    nc = 0 if d.missing(no_contests) else int(no_contests)
    sep = '<span class="sep">-</span>'
    return (f'<div class="big"><span class="w">{w}</span>{sep}<span class="l">{l}</span>{sep}<span class="dd">{dr}</span></div>'
            + (f'<div class="nc">{nc} no contest{"s" if nc != 1 else ""}</div>' if nc else ""))


def fighter_hero(f: Mapping[str, Any], image: Mapping[str, Any] | None, *, eyebrow: str, belts: str,
                 tiles: Sequence[tuple[str, Any]], form: Sequence[str]) -> str:
    """Profile header: photo, name, nickname, belts and bio tiles, with the pro record and recent form."""
    nick = f'<div class="nick">“{d.esc(f.get("nickname"))}”</div>' if not d.missing(f.get("nickname")) else ""
    tile_html = '<div class="tiles">' + "".join(
        f'<div class="tile"><b>{d.esc(v)}</b><span>{d.esc(k)}</span></div>' for k, v in tiles) + "</div>"
    main = (f'<div><div class="eyebrow">{eyebrow}</div><div class="name">{d.esc(f.get("name"))}</div>{nick}'
            f'{f"<div class=belts>{belts}</div>" if belts else ""}{tile_html}</div>')
    rec = (f'<div class="record">{record_figure(f.get("pro_mma_wins"), f.get("pro_mma_losses"), f.get("pro_mma_draws"), f.get("pro_mma_no_contests"))}'
           f'<div class="lbl">Pro MMA record</div>'
           f'{record_bar(f.get("pro_mma_wins"), f.get("pro_mma_losses"), f.get("pro_mma_draws"), f.get("pro_mma_no_contests"))}'
           f"{form_guide(form)}</div>")
    return f'<div class="hero"><div>{avatar(image, f.get("name"), "xl")}</div>{main}{rec}</div>'


def record_card(label: str, wins: Any, losses: Any, draws: Any, no_contests: Any = None) -> str:
    return (f'<div class="card reccard"><div class="lbl">{d.esc(label)}</div>'
            f'<div class="val">{d.esc(d.fmt_record(wins, losses, draws, no_contests))}</div>'
            f"{record_bar(wins, losses, draws, no_contests)}</div>")


def belt_card(reign: Mapping[str, Any], scope: d.Scope) -> str:
    """A title reign on a profile: division, dates, length and defences."""
    interim = str(reign.get("belt")) == "interim"
    won = d.fmt_date(reign.get("won_on"))
    if not d.missing(reign.get("won_bout_id")):
        won = _a(won, d.href("fight", scope, id=int(reign["won_bout_id"])))
    current = d.truthy(reign.get("is_current"))
    ended = "now" if current else d.esc(d.fmt_date(reign.get("ended_on")))
    days = reign.get("days")
    days_text = d.DASH if d.missing(days) else f"{int(days):,}"
    title = f'UFC {d.division_label(reign.get("division_slug"))}{" (interim)" if interim else ""}'
    return (f'<div class="belt{" interim" if interim else ""}"><div class="div">{"🏆 " if not interim else ""}{d.esc(title)}</div>'
            f'<div class="when">{won} to {ended}</div><div class="nums">'
            f'<div><b>{days_text}</b><span>days</span></div><div><b>{d.defences_text(reign.get("defences"))}</b><span>defences</span></div></div>'
            f'<div class="end">{d.esc(d.end_reason_label(reign.get("end_reason")))}</div></div>')


def history_row(b: Mapping[str, Any], fighter_id: int, scope: d.Scope) -> str:
    """One past fight from the fighter's side: result, opponent, method, event, link to the fight."""
    result = d.fighter_result(b.get("outcome"), b.get("winner_fighter_id"), fighter_id)
    opp_id, opp_name = d.opponent(b, fighter_id)
    code = RESULT_CODES.get(result, "U")
    org = d.org_label(str(b.get("org_key") or ""))
    opp = (f'<div><div class="opp">{fighter_link(opp_id, opp_name, scope)} {title_badge(b.get("title_kind"))}</div>'
           f'<div class="small">{d.esc(d.fmt_date(b.get("event_starts_at")))} · {d.esc(d.tidy_weight_class(b.get("weight_class")))}</div></div>')
    meth = (f'<div class="meth">{method_chip(b.get("method_normalized"), None, b.get("method"))}'
            f'<div class="small">{d.esc(" · ".join(x for x in (method_detail(b.get("method_normalized"), b.get("finish_detail"), b.get("method")), d.round_time(b.get("end_round"), b.get("end_time"))) if x and x != d.DASH), "")}</div></div>')
    ev = (f'<div class="ev">{_a(b.get("event_title"), d.href("event", scope, id=int(b["event_id"])))}'
          f'<div class="small">{d.esc(org)}</div></div>')
    go = f'<div class="go">{_a("Fight ›", d.href("fight", scope, id=int(b["bout_id"])))}</div>'
    return f'<div class="hrow r-{code}">{result_badge(result)}{opp}{meth}{ev}{go}</div>'


# ------------------------------------------------------------------------------------------- fight


def corner_card(fighter_id: Any, name: Any, image: Mapping[str, Any] | None, country_code: Any,
                scope: d.Scope, tag: str = "", lose: bool = False) -> str:
    """One fighter on the fight page. `tag` is 'WIN' for the winner; corner colours are never shown."""
    tag_html = f'<span class="tag win">{d.esc(tag)}</span>' if tag else ""
    return (f'<div class="corner{" lose" if lose else ""}">{avatar(image, name, "lg")}{tag_html}'
            f'<div class="fname">{fighter_link(fighter_id, name, scope)}</div>'
            f'<div class="muted">{flag_html(country_code)}{d.esc(country_code, "")}</div></div>')


def tale_of_tape(left: Sequence[str], right: Sequence[str], labels: Sequence[str]) -> str:
    """Rows of 'left value | LABEL | right value' (values already formatted as text)."""
    rows = "".join(f'<div class="tt-row"><div class="l">{d.esc(a)}</div><div class="k">{d.esc(k)}</div>'
                   f'<div class="r">{d.esc(b)}</div></div>' for a, b, k in zip(left, right, labels))
    return f'<div class="tt">{rows}</div>'


@dataclass(frozen=True)
class Compare:
    label: str
    left: float | None
    right: float | None
    left_text: str
    right_text: str
    left_sub: str = ""
    right_sub: str = ""


def compare_rows(rows: Sequence[Compare], left_name: Any, right_name: Any, highlight: str | None) -> str:
    """Mirrored bars per stat. Bars scale to the larger of the two values; `highlight` ('left', 'right' or None)
    colours the winner's side gold and the other slate. Rows where both values are missing are skipped."""
    out = [f'<div class="cmp-head"><div>{d.esc(left_name)}</div><div class="r">{d.esc(right_name)}</div></div>']
    for r in rows:
        if r.left is None and r.right is None:
            continue
        lv, rv = r.left or 0.0, r.right or 0.0
        top = max(lv, rv)
        lw, rw = (lv / top * 100, rv / top * 100) if top > 0 else (0.0, 0.0)
        lc, rc = (' class="hi"' if highlight == "left" else ""), (' class="hi"' if highlight == "right" else "")
        lsub = f'<span class="sub2">{d.esc(r.left_sub)}</span>' if r.left_sub else ""
        rsub = f'<span class="sub2">{d.esc(r.right_sub)}</span>' if r.right_sub else ""
        out.append(f'<div class="cmp-row"><div class="top"><div class="lv">{d.esc(r.left_text)}{lsub}</div>'
                   f'<div class="lab">{d.esc(r.label)}</div><div class="rv">{rsub}{d.esc(r.right_text)}</div></div>'
                   f'<div class="bars"><div class="bl"><span{lc} style="width:{lw:.1f}%"></span></div>'
                   f'<div class="br"><span{rc} style="width:{rw:.1f}%"></span></div></div></div>')
    return f'<div class="cmp">{"".join(out)}</div>'


# ------------------------------------------------------------------------------------------- champions


def champion_card(reign: Mapping[str, Any], image: Mapping[str, Any] | None, last_fight_html: str,
                  scope: d.Scope, division_href: str | None = None, note: str = "") -> str:
    """A current champion: division, photo, name, reign so far and defences (when known) and last fight.

    The photo credit is printed under the photo. `note` is a short muted line (e.g. the board date).
    """
    interim = str(reign.get("belt")) == "interim"
    division = d.division_label(reign.get("division_slug")).removeprefix("Women's ")
    div = f'{"Interim · " if interim else ""}{division}'
    days, defences = reign.get("days"), reign.get("defences")
    nums = ""
    if not d.missing(days) or not d.missing(defences):
        days_text = d.DASH if d.missing(days) else f"{int(days):,}"
        nums = (f'<div class="nums"><div><b>{days_text}</b><span>days as champ</span></div>'
                f'<div><b>{d.defences_text(defences)}</b><span>defences</span></div></div>')
    head = _a(div, division_href) if division_href else d.esc(div)
    return (f'<div class="ccard{" interim" if interim else ""}"><div class="div">{head}</div>'
            f'{avatar(image, reign.get("fighter_name"), "lg")}'
            f'<div class="cname">{flag_html(reign.get("country_code"))}'
            f'{fighter_link(reign.get("fighter_id"), reign.get("fighter_name"), scope)}</div>{nums}'
            + (f'<div class="cnote">{d.esc(note)}</div>' if note else "")
            + f'<div class="last">{last_fight_html}</div></div>')


def title_fight_card(row: Mapping[str, Any], image: Mapping[str, Any] | None, scope: d.Scope) -> str:
    """The latest title fight in a division, led by its winner (for promotions with no published champions)."""
    h = d.bout_headline(row)
    division = d.division_label(row.get("division_slug"))
    if h.connector == "def.":
        lead = (f'<div class="cname">{fighter_link(h.first_id, h.first_name, scope)}</div>'
                f'<div class="last">def. {fighter_link(h.second_id, h.second_name, scope)}<br>')
        pic = avatar(image, h.first_name, "lg")
    else:
        lead = (f'<div class="cname">{fighter_link(h.first_id, h.first_name, scope)} <span class="muted">vs</span> '
                f'{fighter_link(h.second_id, h.second_name, scope)}</div><div class="last">{d.esc(h.note)}<br>')
        pic = ""
    detail = " · ".join(x for x in (d.fmt_date(row.get("event_starts_at")),
                                     d.method_label(row.get("method_normalized"), None, row.get("method"))) if x != d.DASH)
    kind = "Interim title fight" if str(row.get("title_kind")) == "interim" else "Title fight"
    return (f'<div class="ccard interim"><div class="div">{d.esc(division)}</div>{pic}{lead}'
            f'<span class="dim">{_a(detail, d.href("fight", scope, id=int(row["bout_id"])))} · {kind}</span></div></div>')


def _year_ticks(start: date, end: date, max_ticks: int = 8) -> list[int]:
    span = max(end.year - start.year, 1)
    step = next(s for s in (1, 2, 5, 10, 20) if span / s <= max_ticks)
    first = (start.year // step + 1) * step
    return list(range(first, end.year + 1, step))


def reign_timeline(reigns: pd.DataFrame, today: date, scope: d.Scope) -> str:
    """Lineage of one division on a time axis: an undisputed lane and, if any, a thinner interim lane.

    Each reign is a segment linked to the champion, with name, dates and length in its tooltip; names are printed
    inside segments wide enough to hold them. The current reign gets a white outline.
    """
    rows = reigns.dropna(subset=["won_on"]).sort_values("won_on")
    if rows.empty:
        return ""
    start = pd.Timestamp(rows["won_on"].min()).date()
    span = max((today - start).days, 1)

    def seg(r: Mapping[str, Any], css: str) -> str:
        won = pd.Timestamp(r["won_on"]).date()
        end = today if d.missing(r.get("ended_on")) else pd.Timestamp(r["ended_on"]).date()
        left = (won - start).days / span * 100
        width = max((end - won).days / span * 100, 0.35)
        name = str(r.get("fighter_name") or "")
        tip = (f'{name}: {d.fmt_date(won)} to {"now" if d.missing(r.get("ended_on")) else d.fmt_date(end)}'
               f' ({d.fmt_days(r.get("days"))})')
        label = name.split()[-1] if name and width >= 6 else ""
        cur = " cur" if d.missing(r.get("ended_on")) else ""
        url = d.href("fighter", scope, id=int(r["fighter_id"])) if not d.missing(r.get("fighter_id")) else "#"
        return (f'<a class="seg {css}{cur}" href="{d.esc(url)}" target="_self" title="{d.esc(tip)}" '
                f'style="left:{left:.2f}%;width:{width:.2f}%">{d.esc(label, "")}</a>')

    und = rows[rows["belt"] != "interim"]
    inter = rows[rows["belt"] == "interim"]
    lanes = '<div class="lane-lab">Undisputed</div><div class="lane">' + "".join(
        seg(r, GOLD_SHADES[i % 3]) for i, (_, r) in enumerate(und.iterrows())) + "</div>"
    if not inter.empty:
        lanes += '<div class="lane-lab">Interim</div><div class="lane thin">' + "".join(
            seg(r, "int") for _, r in inter.iterrows()) + "</div>"
    ticks = "".join(f'<span style="left:{(date(y, 1, 1) - start).days / span * 100:.2f}%">{y}</span>'
                    for y in _year_ticks(start, today))
    return f'<div class="timeline">{lanes}<div class="ticks">{ticks}</div></div>'


def longest_reign_bars(longest: pd.DataFrame, scope: d.Scope) -> str:
    """Horizontal bars of the longest reigns, scaled to the longest."""
    if longest.empty:
        return ""
    top = max(int(longest["days"].max() or 0), 1)
    rows = []
    for _, r in longest.iterrows():
        current = d.missing(r.get("ended_on"))
        label = (f'{fighter_link(r.get("fighter_id"), r.get("fighter_name"), scope)} '
                 f'<span class="muted">· {d.esc(d.division_label(r.get("division_slug")))} · '
                 f'{d.defences_text(r.get("defences"))} defences{" · current" if current else ""}</span>')
        rows.append((label, d.fmt_days(r.get("days")), int(r["days"]) / top, "var(--gold)" if current else "#C8932B"))
    return hbars(rows)


# ------------------------------------------------------------------------------------------- rankings


def movement_html(movement: Any, is_new: Any) -> str:
    """'NEW', '▲2' or '▼1'; '' when unchanged or unknown."""
    if d.truthy(is_new):
        return '<span class="mv new">NEW</span>'
    if d.missing(movement):
        return ""
    m = int(movement)
    if m > 0:
        return f'<span class="mv up" title="Up {m}">▲{m}</span>'
    if m < 0:
        return f'<span class="mv down" title="Down {-m}">▼{-m}</span>'
    return ""  # unchanged: nothing, so the arrows stand out


def _rank_row(r: Mapping[str, Any], scope: d.Scope) -> str:
    champ = d.truthy(r.get("is_champion")) or (not d.missing(r.get("rank")) and int(r["rank"]) == 0)
    rank = "C" if champ else ("" if d.missing(r.get("rank")) else str(int(r["rank"])))
    return (f'<div class="rk{" champ" if champ else ""}"><span class="no">{rank}</span>'
            f'{avatar(r if has_credited_photo(r) else None, r.get("fighter_name"), "xs", credit=False)}'
            f'<span class="who">{flag_html(r.get("country_code"))}{fighter_link(r.get("fighter_id"), r.get("fighter_name"), scope)}</span>'
            f"{movement_html(r.get('movement'), r.get('is_new'))}</div>")


def division_title(slug: Any) -> str:
    """'mens-pound-for-pound' -> "Men's pound-for-pound", 'pound-for-pound' -> 'Pound-for-pound'."""
    text = "" if d.missing(slug) else str(slug)
    if text.endswith("pound-for-pound"):
        return {"mens-": "Men's pound-for-pound", "womens-": "Women's pound-for-pound"}.get(
            text.removesuffix("pound-for-pound"), "Pound-for-pound")
    return d.division_label(text)


def is_p4p(slug: Any) -> bool:
    return not d.missing(slug) and str(slug).endswith("pound-for-pound")


def ranking_card(rows: pd.DataFrame, scope: d.Scope, top: int = 5, title: str | None = None) -> str:
    """One division's board: the champion and the top `top` contenders, with the rest behind 'More'.

    Small photos carry no caption here; the page lists their credits (see `photo_credits`).
    """
    rows = rows.sort_values("rank")
    head = title or division_title(rows["division_slug"].iloc[0])
    shown = rows.to_dict("records")
    is_champ = [d.truthy(r.get("is_champion")) or int(r["rank"]) == 0 for r in shown]
    champs = [r for r, c in zip(shown, is_champ) if c]
    rest = [r for r, c in zip(shown, is_champ) if not c]
    first, more = rest[:top], rest[top:]
    body = "".join(_rank_row(r, scope) for r in champs + first)
    if more:
        body += (f'<details class="more-rk"><summary>Ranks {int(more[0]["rank"])} to {int(more[-1]["rank"])}</summary>'
                 + "".join(_rank_row(r, scope) for r in more) + "</details>")
    return f'<div class="card rcard"><h4>{d.esc(head)}</h4>{body}</div>'


def photo_credits(items: Iterable[tuple[Any, Mapping[str, Any] | None]]) -> str:
    """One line crediting every small photo shown in a section (name, photographer, licence, source).

    Thumbnails are too small for a caption each, so their CC credits are listed together under the section, in a
    collapsed line that opens on click (on the same page as the photos).
    Items without a full credit are skipped (their photos are not shown either). Duplicate names count once.
    """
    seen: set[str] = set()
    parts = []
    for name, image in items:
        if not has_credited_photo(image) or str(name) in seen:
            continue
        seen.add(str(name))
        licence_url = _safe_url(image.get("license_url"))
        lic = (f'<a href="{d.esc(licence_url)}" target="_blank" rel="noopener">{d.esc(image["license"])}</a>'
               if licence_url else d.esc(image["license"]))
        source = _safe_url(image.get("source_page"))
        who = (f'<a href="{d.esc(source)}" target="_blank" rel="noopener">{d.esc(name)}</a>' if source else d.esc(name))
        parts.append(f"{who}: {d.esc(image['artist'])}, {lic}")
    if not parts:
        return ""
    n = len(parts)
    return (f'<details class="credits"><summary>Photo credits: {n} Creative Commons photo{"s" if n != 1 else ""} from '
            f'Wikimedia Commons</summary>{"; ".join(parts)}.</details>')


# ------------------------------------------------------------------------------------------- fighter search


def fighter_card(f: Mapping[str, Any], scope: d.Scope, meta: str | None = None) -> str:
    """Search result: initials avatar, name, nickname, flag, organisations, bouts and last bout.

    `meta` replaces the organisations and bouts line (plain text, escaped here). When the row carries a
    credited photo (`url`, `artist`, `license`) it is shown; list its credit with `photo_credits`.
    """
    nick = f'<div class="fnick">“{d.esc(f.get("nickname"))}”</div>' if not d.missing(f.get("nickname")) else ""
    org_names = ", ".join(d.org_label(k) for k in str(f.get("orgs") or "").split(",") if k)
    bouts = 0 if d.missing(f.get("bouts")) else int(f["bouts"])
    meta = meta if meta is not None else " · ".join(x for x in (org_names, f"{bouts} fight{'s' if bouts != 1 else ''}",
                                  f"last {d.fmt_date(f.get('last_bout_at'))}" if not d.missing(f.get("last_bout_at")) else "") if x)
    url = d.href("fighter", scope, id=int(f["fighter_id"]))
    photo = f if has_credited_photo(f) else None  # credited under the results (photo_credits)
    return (f'<a class="fcard" href="{d.esc(url)}" target="_self">{avatar(photo, f.get("name"), "sm", credit=False)}'
            f'<div><div class="fn">{flag_html(f.get("country_code"))}{d.esc(f.get("name"))}</div>{nick}'
            f'<div class="fmeta">{d.esc(meta)}</div></div></a>')
