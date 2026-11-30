"""Pure display rules for the dashboard: no Streamlit, no I/O, so they are unit tested.

Corner rules (silver/README.md):
1. Where `corner_reliable` is false, corner A is often just the listed winner: never show corner labels or
   corner order; show winner and loser only.
2. Where it is true, corner order may be shown, but corner win rate is never presented as a stat.
Null handling: every formatter accepts None, pandas NA or NaN and returns a readable placeholder.
"""

from __future__ import annotations

import html
import math
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlencode

import pandas as pd

DASH = "–"  # en dash, used as the empty-cell placeholder
UFCALENDAR_URL = "https://www.ufcalendar.com"

ORG_LABELS: dict[str, str] = {
    "ufc": "UFC",
    "dwcs": "Contender Series",
    "pfl": "PFL",
    "oktagon": "OKTAGON",
    "rizin": "RIZIN",
}
ORG_KEYS: tuple[str, ...] = tuple(ORG_LABELS)
ORGS: tuple[str, ...] = ("ufc", "pfl", "oktagon", "rizin")  # the organisations a viewer can pick

METHOD_LABELS: dict[str, str] = {
    "ko_tko": "KO/TKO",
    "submission": "Submission",
    "technical_submission": "Technical submission",
    "decision_unanimous": "Decision (unanimous)",
    "decision_split": "Decision (split)",
    "decision_majority": "Decision (majority)",
    "decision": "Decision",
    "dq": "Disqualification",
    "no_contest": "No contest",
    "draw": "Draw",
}
METHOD_GROUPS: dict[str, str] = {
    "ko_tko": "KO/TKO",
    "submission": "Submission",
    "technical_submission": "Submission",
    "decision_unanimous": "Decision",
    "decision_split": "Decision",
    "decision_majority": "Decision",
    "decision": "Decision",
}
_DECISION_DETAILS = {"unanimous", "split", "majority"}


def missing(value: Any) -> bool:
    """True for None, pandas NA/NaT, NaN and empty strings."""
    if value is None or value is pd.NA or value is pd.NaT:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str) and not value.strip():
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def truthy(value: Any) -> bool:
    """True only for a real true value; null counts as false."""
    return not missing(value) and bool(value)


def esc(value: Any, placeholder: str = DASH) -> str:
    """HTML-escape a value for display; source text is untrusted."""
    return placeholder if missing(value) else html.escape(str(value))


@dataclass(frozen=True)
class Scope:
    """What the viewer is looking at: one organisation (or all) and whether Contender Series is included.

    Contender Series is UFC's development series, not an organisation: it is part of the UFC view, styled
    apart, and can be switched off. `keys` are the event-level keys (see `org_key`) the scope covers.
    """

    org: str = "all"
    dwcs: bool = True

    @property
    def keys(self) -> list[str]:
        base = list(ORGS) if self.org == "all" else [self.org]
        keys = [k for k in ORG_KEYS if k in base or (k == "dwcs" and "ufc" in base)]
        return keys if self.dwcs else [k for k in keys if k != "dwcs"]

    @property
    def shows_ufc(self) -> bool:
        return self.org in ("all", "ufc")

    def params(self) -> dict[str, str]:
        out = {} if self.org == "all" else {"org": self.org}
        if not self.dwcs:
            out["dwcs"] = "0"
        return out

    @property
    def label(self) -> str:
        return "All organisations" if self.org == "all" else org_label(self.org)


ALL = Scope()


def parse_scope(org: str | None, dwcs: str | None = None, legacy_orgs: str | None = None) -> Scope:
    """Scope from the URL. Unknown orgs mean all. Old links (`orgs=pfl` or `orgs=ufc,dwcs`) still work."""
    key = (org or "").strip().lower()
    if key not in ORGS and legacy_orgs:
        picked = {k for k in parse_orgs(legacy_orgs) if k != "dwcs"}
        key = picked.pop() if len(picked) == 1 else "all"
    return Scope(key if key in ORGS else "all", str(dwcs or "1").strip() != "0")


def href(view: str, scope: Scope | None = None, **params: Any) -> str:
    """Relative link inside the app. The scope (organisation, Contender Series) travels with every link."""
    query: dict[str, Any] = {"view": view}
    query.update({k: v for k, v in params.items() if not missing(v)})
    if scope is not None:
        query.update(scope.params())
    return "?" + urlencode(query)


def link(text: Any, url: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}" target="_self">{esc(text)}</a>'


def html_table(headers: Sequence[str] | None, rows: Iterable[Sequence[str]], css_class: str = "t") -> str:
    """Static table (no download or copy toolbar). Cells must already be escaped HTML. No headers, no thead."""
    head = "<thead><tr>" + "".join(f"<th>{html.escape(h)}</th>" for h in headers) + "</tr></thead>" if headers else ""
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f'<div class="tw"><table class="{css_class}">{head}<tbody>{body}</tbody></table></div>'


def parse_orgs(raw: str | None) -> list[str]:
    """Organisations from the URL; unknown keys dropped; empty or absent means all."""
    if not raw:
        return list(ORG_KEYS)
    keys = [k for k in (p.strip().lower() for p in raw.split(",")) if k in ORG_LABELS]
    return keys or list(ORG_KEYS)


def org_key(org: Any, is_contender_series: Any) -> str:
    """Contender Series is shown apart from official UFC events."""
    if truthy(is_contender_series):
        return "dwcs"
    return "" if missing(org) else str(org).lower()


def org_label(key: str) -> str:
    return ORG_LABELS.get(key, key.upper() if key else DASH)


def tidy_weight_class(value: Any) -> str:
    """'Light heavyweight' -> 'Light Heavyweight'; words with digits ('108lb', '80kg') unchanged."""
    if missing(value):
        return DASH
    words = str(value).split()
    return " ".join(w[:1].upper() + w[1:] if w[:1].isalpha() and w[:1].islower() else w for w in words)


def method_label(method_normalized: Any, finish_detail: Any = None, method: Any = None) -> str:
    """'KO/TKO (Punches)', 'Decision (split)', 'Submission (Rear-Naked Choke)'."""
    if missing(method_normalized):
        return DASH if missing(method) else str(method)
    key = str(method_normalized)
    label = METHOD_LABELS.get(key, key.replace("_", " ").capitalize())
    if missing(finish_detail):
        return label
    detail = str(finish_detail).strip()
    if key in {"decision", "draw"}:
        # Plain 'decision' and 'draw' gain the kind; the other decision labels already carry it.
        return f"{label} ({detail.lower()})" if detail.lower() in _DECISION_DETAILS else label
    if key.startswith("decision") or detail.lower() == label.lower():
        return label
    return f"{label} ({detail})"


def round_time(end_round: Any, end_time: Any) -> str:
    if missing(end_round):
        return DASH
    return f"R{int(end_round)} {end_time}" if not missing(end_time) else f"R{int(end_round)}"


def fighter_result(outcome: Any, winner_id: Any, fighter_id: int) -> str:
    """Result from one fighter's side, without using corners."""
    o = "" if missing(outcome) else str(outcome)
    if o in {"a_win", "b_win"}:
        if missing(winner_id):
            return "Unknown"
        return "Win" if int(winner_id) == int(fighter_id) else "Loss"
    return {"draw": "Draw", "no_contest": "No contest", "cancelled": "Cancelled"}.get(o, "Unknown")


def opponent(row: Mapping[str, Any], fighter_id: int) -> tuple[Any, Any]:
    if not missing(row.get("fighter_a_id")) and int(row["fighter_a_id"]) == int(fighter_id):
        return row.get("fighter_b_id"), row.get("fighter_b_name")
    return row.get("fighter_a_id"), row.get("fighter_a_name")


@dataclass(frozen=True)
class Headline:
    """How to show the two fighters of a bout. `connector` is 'def.' or 'vs'."""

    first_id: Any
    first_name: Any
    connector: str
    second_id: Any
    second_name: Any
    note: str  # '', 'Draw', 'No contest', 'Result unknown', 'Cancelled'
    corner_order: bool  # True only when the order shown is the real corner order


def bout_headline(row: Mapping[str, Any]) -> Headline:
    """Winner first for decided bouts. Otherwise the listed order, flagged as corner order only when reliable."""
    a = (row.get("fighter_a_id"), row.get("fighter_a_name"))
    b = (row.get("fighter_b_id"), row.get("fighter_b_name"))
    outcome = "" if missing(row.get("outcome")) else str(row["outcome"])
    winner = row.get("winner_fighter_id")
    reliable = truthy(row.get("corner_reliable"))
    if outcome in {"a_win", "b_win"} and not missing(winner):
        if not missing(b[0]) and int(winner) == int(b[0]):
            a, b = b, a
        return Headline(a[0], a[1], "def.", b[0], b[1], "", False)
    note = {"draw": "Draw", "no_contest": "No contest", "cancelled": "Cancelled"}.get(outcome, "Result unknown")
    return Headline(a[0], a[1], "vs", b[0], b[1], note, reliable)


def order_note(headline: Headline, corner_reliable: Any) -> str:
    """Explain the order the two fighters are shown in, without ever labelling an unreliable corner."""
    if headline.connector == "def.":
        return "Winner listed first."
    if headline.corner_order:
        return ("Listed in corner order (corner A first). Corner A is often the favourite or higher-ranked fighter, "
                "so it says nothing about performance.")
    return ("Listed in the source's order. Corners are not shown: in this part of the data the source lists the "
            "winner first, so the corner is not a real corner.")


def fmt_record(wins: Any, losses: Any, draws: Any = None, no_contests: Any = None) -> str:
    """'29-1-0', plus ' (2 NC)' when there are no contests."""
    if all(missing(v) for v in (wins, losses, draws)):
        return DASH
    w, l, d = (0 if missing(v) else int(v) for v in (wins, losses, draws))
    text = f"{w}-{l}-{d}"
    if not missing(no_contests) and int(no_contests) > 0:
        text += f" ({int(no_contests)} NC)"
    return text


def age_years(dob: Any, today: date) -> int | None:
    if missing(dob):
        return None
    if isinstance(dob, datetime):
        dob = dob.date()
    if not isinstance(dob, date):
        try:
            dob = pd.to_datetime(dob).date()
        except (TypeError, ValueError):
            return None
    years = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return years if 0 < years < 100 else None


def fmt_number(value: Any, digits: int = 2, suffix: str = "") -> str:
    return DASH if missing(value) else f"{float(value):.{digits}f}{suffix}"


def fmt_pct(fraction: Any) -> str:
    """Source stores accuracy and defence as fractions (0.58)."""
    return DASH if missing(fraction) else f"{float(fraction) * 100:.0f}%"


def fmt_cm(value: Any) -> str:
    return DASH if missing(value) else f"{float(value):.0f} cm"


def fmt_date(value: Any) -> str:
    if missing(value):
        return DASH
    ts = pd.Timestamp(value)
    return f"{ts.day} {ts.strftime('%b %Y')}"


def fmt_seconds(value: Any) -> str:
    if missing(value):
        return DASH
    s = int(value)
    return f"{s // 60}:{s % 60:02d}"


def landed_of(landed: Any, attempted: Any) -> str:
    if missing(landed):
        return DASH
    return f"{int(landed)} of {int(attempted)}" if not missing(attempted) else str(int(landed))


def dataset_summary(history: pd.DataFrame, fighter_id: int) -> dict[str, Any]:
    """Record and win/loss methods across the bouts in `history` (one fighter's rows from `bout`)."""
    results = [fighter_result(r["outcome"], r["winner_fighter_id"], fighter_id) for _, r in history.iterrows()]
    counts = {k: results.count(k) for k in ("Win", "Loss", "Draw", "No contest", "Unknown")}
    win_methods: dict[str, int] = {"KO/TKO": 0, "Submission": 0, "Decision": 0, "Other": 0}
    loss_methods: dict[str, int] = dict.fromkeys(win_methods, 0)
    for result, (_, row) in zip(results, history.iterrows()):
        if result not in {"Win", "Loss"}:
            continue
        mn = row.get("method_normalized")
        group = METHOD_GROUPS.get("" if missing(mn) else str(mn), "Other")
        (win_methods if result == "Win" else loss_methods)[group] += 1
    return {"counts": counts, "win_methods": win_methods, "loss_methods": loss_methods}


def normalise(text: Any) -> str:
    """Lower case without accents, for search ('Díaz' matches 'diaz')."""
    if missing(text):
        return ""
    decomposed = unicodedata.normalize("NFKD", str(text))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def search_fighters(index: pd.DataFrame, query: str, orgs: Sequence[str], limit: int = 50) -> pd.DataFrame:
    """Every query word must appear in the name or nickname. Fighters who fought in a selected org only."""
    words = normalise(query).split()
    if not words:
        return index.iloc[0:0]
    haystack = (index["name"].map(normalise) + " " + index["nickname"].map(normalise))
    mask = pd.Series(True, index=index.index)
    for w in words:
        mask &= haystack.str.contains(w, regex=False)
    selected = set(orgs)
    in_orgs = index["orgs"].map(lambda v: bool(selected & set(str(v).split(","))) if not missing(v) else False)
    found = index[mask & in_orgs].copy()
    # Exact name matches first, then the most active fighters.
    found["_exact"] = found["name"].map(normalise) == " ".join(words)
    found = found.sort_values(["_exact", "bouts"], ascending=[False, False])
    return found.drop(columns="_exact").head(limit)


def freshness_note(fetched_at: Any) -> str:
    """Footer text for the latest source fetch; empty when unknown, so the footer never breaks."""
    if missing(fetched_at):
        return ""
    return f"Data last updated {fmt_date(fetched_at)}."


def initials(name: Any) -> str:
    """Up to two initials for the photo placeholder ("Islam Makhachev" -> "IM")."""
    parts = [p for p in str(name or "").split() if p[:1].isalpha()]
    if not parts:
        return "?"
    picked = parts[:1] + parts[1:][-1:]
    return "".join(p[0].upper() for p in picked)


# ------------------------------------------------------------------------------------- titles and reigns
# `title_kind` on bout (silver/README.md, "Title fights and reigns"); use it instead of `is_title`, which is
# also true for superfights and tournament finals.
TITLE_KIND_LABELS: dict[str, str] = {
    "undisputed": "Title fight",
    "interim": "Interim title fight",
    "superfight": "Superfight",
    "tournament_final": "Tournament final",
}
END_REASON_LABELS: dict[str, str] = {
    "lost": "Lost the title",
    "vacated": "Vacated",
    "stripped": "Stripped",
    "promoted": "Promoted to undisputed",
    "unified": "Won the undisputed title",
    "current": "Current champion",
    "unrecorded": "Not recorded",
}
WON_HOW_LABELS: dict[str, str] = {
    "title_fight": "Title fight",
    "promoted": "Promoted from interim",
    "awarded": "Awarded (promotion merger)",
}
# Heaviest first, then the women's divisions; unknown slugs go last in name order.
DIVISION_ORDER: tuple[str, ...] = (
    "heavyweight", "light-heavyweight", "middleweight", "welterweight", "lightweight", "featherweight",
    "bantamweight", "flyweight", "womens-featherweight", "womens-bantamweight", "womens-flyweight",
    "womens-strawweight",
)


def title_kind_label(title_kind: Any) -> str:
    """Badge text for a title bout, or '' when the bout is not one."""
    if missing(title_kind):
        return ""
    key = str(title_kind)
    return TITLE_KIND_LABELS.get(key, key.replace("_", " ").capitalize())


def division_label(slug: Any) -> str:
    """'womens-bantamweight' -> "Women's Bantamweight", 'light-heavyweight' -> 'Light Heavyweight'."""
    if missing(slug):
        return DASH
    text = str(slug)
    women = text.startswith("womens-")
    words = " ".join(w.capitalize() for w in text.removeprefix("womens-").split("-"))
    return f"Women's {words}" if women else words


def division_rank(slug: Any) -> tuple[int, str]:
    text = "" if missing(slug) else str(slug)
    return (DIVISION_ORDER.index(text) if text in DIVISION_ORDER else len(DIVISION_ORDER), text)


def end_reason_label(end_reason: Any) -> str:
    if missing(end_reason):
        return DASH
    key = str(end_reason)
    return END_REASON_LABELS.get(key, key.replace("_", " ").capitalize())


def won_how_label(won_how: Any) -> str:
    if missing(won_how):
        return DASH
    key = str(won_how)
    return WON_HOW_LABELS.get(key, key.replace("_", " ").capitalize())


def belt_label(belt: Any) -> str:
    return "Interim champion" if not missing(belt) and str(belt) == "interim" else "Champion"


def reign_days(won_on: Any, ended_on: Any, today: date) -> int | None:
    """Days from winning to losing the belt, or to `today` while current (silver's definition)."""
    if missing(won_on):
        return None
    start = pd.Timestamp(won_on).date()
    end = today if missing(ended_on) else pd.Timestamp(ended_on).date()
    return max((end - start).days, 0)


def fmt_days(days: int | None) -> str:
    """'2,457 days'."""
    if days is None:
        return DASH
    return f"{days:,} day{'s' if days != 1 else ''}"


def with_reign_days(reigns: pd.DataFrame, today: date) -> pd.DataFrame:
    """Adds `days` and `is_current` (no end date) to a `title_reign` frame."""
    out = reigns.copy()
    out["days"] = [reign_days(w, e, today) for w, e in zip(out["won_on"], out["ended_on"])]
    out["is_current"] = out["ended_on"].map(missing)
    return out


def current_champions(reigns: pd.DataFrame) -> pd.DataFrame:
    """Reigns still running, by division (heaviest first), undisputed before interim."""
    cur = reigns[reigns["ended_on"].map(missing)].copy()
    cur["_div"] = cur["division_slug"].map(division_rank)
    cur["_belt"] = (cur["belt"] != "undisputed").astype(int)
    return cur.sort_values(["_div", "_belt", "won_on"]).drop(columns=["_div", "_belt"])


def longest_reigns(reigns: pd.DataFrame, today: date, limit: int = 10, belt: str = "undisputed") -> pd.DataFrame:
    """Longest reigns of one belt type, current ones counted up to `today`."""
    out = with_reign_days(reigns[reigns["belt"] == belt], today)
    return out.sort_values(["days", "won_on"], ascending=[False, True]).head(limit)


def defences_text(defences: Any) -> str:
    return DASH if missing(defences) else str(int(defences))


# ------------------------------------------------------------------------------------- sorting
# The current champions tables are sorted by two widgets, a column and an order (in place, no page reload), so they
# stay static HTML and sorting never queries. Column key -> header label.
CHAMPION_SORT_COLUMNS: dict[str, str] = {
    "division": "Division", "champion": "Champion", "won": "Won", "days": "Reign so far", "defences": "Defences",
}
SORT_ORDERS: tuple[str, str] = ("Ascending", "Descending")


def parse_sort(column: Any, direction: Any, columns: Mapping[str, str], default: str = "division") -> tuple[str, bool]:
    """(column, descending) from URL values; unknown values fall back to `default`, ascending."""
    col = "" if missing(column) else str(column)
    return (col if col in columns else default), (not missing(direction) and str(direction) == "desc")


def is_womens(slug: Any) -> bool:
    return not missing(slug) and str(slug).startswith("womens-")


def sort_champions(current: pd.DataFrame, key: str, descending: bool) -> pd.DataFrame:
    """Sort the current champions table; ties keep division order (heaviest first)."""
    out = current.copy()
    out["_div"] = out["division_slug"].map(division_rank)
    sort_col = {"division": "_div", "champion": "_name", "won": "won_on", "days": "days", "defences": "defences"}[key]
    out["_name"] = out["fighter_name"].map(normalise)
    out = out.sort_values([sort_col, "_div"], ascending=[not descending, True], kind="mergesort", na_position="last")
    return out.drop(columns=["_div", "_name"])


@dataclass(frozen=True)
class LastFight:
    """A champion's latest bout, from their side: 'Win' vs opponent, with date and method."""

    bout_id: Any
    result: str
    opponent_id: Any
    opponent_name: Any
    date: str
    method: str
    title: str  # title_kind label, '' when not a title bout


def last_fight(row: Mapping[str, Any] | None, fighter_id: int) -> LastFight | None:
    """None when the fighter has no recorded bout."""
    if not row or missing(row.get("bout_id")):
        return None
    opp_id, opp_name = opponent(row, fighter_id)
    return LastFight(row["bout_id"], fighter_result(row.get("outcome"), row.get("winner_fighter_id"), fighter_id),
                     opp_id, opp_name, fmt_date(row.get("event_starts_at")),
                     method_label(row.get("method_normalized"), None, row.get("method")),
                     title_kind_label(row.get("title_kind")))


def last_fight_lead(result: str) -> str:
    """Words before the opponent: 'def.' for a win (the app's usual wording), else what happened."""
    return {"Win": "def.", "Loss": "Lost to", "Draw": "Draw vs", "No contest": "No contest vs"}.get(result, "vs")
