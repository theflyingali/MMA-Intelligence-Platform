"""Title fight kinds and UFC title reigns.

Pure Python (no Spark), so the rules are unit-tested directly; `build.py` applies them.

**Title kind** comes from the source's raw weight class on title bouts:
- `undisputed`: the weight class is just a division ("Light Heavyweight", "Women's Bantamweight").
- `interim`: it starts with "Interim".
- `superfight`: the 1995 to 1996 "Superfight" bouts, before divisional belts.
- `tournament_final`: anything else, e.g. "Ultimate Fighter 28 Heavyweight" (TUF finals), "Road to 4 Lightweight",
  "13 Heavyweight" and "Ultimate Japan Heavyweight" (1990s one-night tournaments).

**Reigns** (UFC only): walk each division's undisputed and interim title bouts in date order, together with
hand-curated events the source does not record (vacated, stripped, interim promoted to undisputed), in
`data/ufc_title_events.csv`. A reign ends when the champion loses a title bout, or at a curated event. If a title
bout for the same belt happens without the current holder and no curated event explains it, the reign ends with
`end_reason = 'unrecorded'`: a gap to curate, counted in the data-quality report.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

INTERIM_PATTERN = r"(?i)^\s*interim\b"
SUPERFIGHT_PATTERN = r"(?i)^\s*superfight\s*$"
# A plain division name, optionally women's; anything with a number, a season or a tournament name is not.
DIVISION_PATTERN = (r"(?i)^\s*(women'?s\s+)?(strawweight|flyweight|bantamweight|featherweight|lightweight|welterweight|"
                    r"middleweight|light\s+heavyweight|heavyweight|super\s+heavyweight)\s*$")
TITLE_KINDS = ("undisputed", "interim", "superfight", "tournament_final")
END_REASONS = ("lost", "vacated", "stripped", "promoted", "unified", "unrecorded", "current")
EVENT_TYPES = ("vacated", "stripped", "promoted", "awarded")
EVENTS_FILE = Path(__file__).parent / "data" / "ufc_title_events.csv"
OVERRIDES_FILE = Path(__file__).parent / "data" / "ufc_title_bout_overrides.csv"


def title_kind(is_title: Any, weight_class: Any) -> str | None:
    """Kind of title bout from the raw weight class; None for non-title bouts."""
    if not is_title:
        return None
    wc = str(weight_class or "")
    if re.search(INTERIM_PATTERN, wc):
        return "interim"
    if re.search(SUPERFIGHT_PATTERN, wc):
        return "superfight"
    if re.search(DIVISION_PATTERN, wc):
        return "undisputed"
    return "tournament_final"


def _rows(path: Path) -> list[dict[str, str]]:
    """CSV rows, skipping comment lines that start with '#'."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(line for line in fh if line.strip() and not line.lstrip().startswith("#")))


def load_bout_overrides(path: Path = OVERRIDES_FILE) -> dict[int, str]:
    """bout_id -> title kind, for title bouts the source labels wrongly."""
    out = {}
    for r in _rows(path):
        if r["title_kind"] not in TITLE_KINDS:
            raise ValueError(f"unknown title_kind {r['title_kind']!r} in {path.name}")
        out[int(r["bout_id"])] = r["title_kind"]
    return out


@dataclass(frozen=True)
class TitleEvent:
    """A curated change the source does not record."""

    date: datetime
    division_slug: str
    fighter_name: str
    event_type: str  # vacated | stripped | promoted | awarded (made champion without a UFC title fight, e.g. WEC merger)
    belt: str = "undisputed"  # the belt the event applies to (a promotion applies to an interim belt)
    note: str = ""


def load_events(path: Path = EVENTS_FILE) -> list[TitleEvent]:
    """Read the curated title changes. A missing file is an error (an upload that left it out would
    otherwise build wrong reigns without complaint); tests pass `--title-events none` instead."""
    if not path.exists():
        raise FileNotFoundError(f"curated title events not found: {path}")
    out = []
    for r in _rows(path):
        if r["event_type"] not in EVENT_TYPES:
            raise ValueError(f"unknown event_type {r['event_type']!r} in {path.name}")
        out.append(TitleEvent(datetime.fromisoformat(r["date"]), r["division_slug"].strip(), r["fighter"].strip(),
                              r["event_type"], (r.get("belt") or "undisputed").strip(), (r.get("note") or "").strip()))
    return out


@dataclass
class Reign:
    division_slug: str
    belt: str  # undisputed | interim
    fighter_id: int
    fighter_name: str
    won_at: datetime
    won_bout_id: int | None
    won_how: str  # title_fight | promoted | awarded
    defences: int = 0
    last_title_win_at: datetime | None = None
    ended_at: datetime | None = None
    ended_bout_id: int | None = None
    end_reason: str = "current"
    title_fights: list[int] = field(default_factory=list)


def _naive(ts: Any) -> datetime:
    ts = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts
    return ts.replace(tzinfo=None) if isinstance(ts, datetime) else datetime.fromisoformat(str(ts)).replace(tzinfo=None)


def build_reigns(bouts: Iterable[dict[str, Any]], events: Iterable[TitleEvent] = ()) -> list[Reign]:
    """Reigns from UFC title bouts plus curated events.

    Each bout needs: bout_id, event_starts_at, division_slug, kind (undisputed or interim), outcome,
    fighter_a_id, fighter_a_name, fighter_b_id, fighter_b_name, winner_fighter_id.
    Curated events on the same day are applied before that day's bouts.
    """
    timeline: list[tuple[datetime, int, Any]] = []
    for b in bouts:
        if b["kind"] in ("undisputed", "interim") and b.get("division_slug"):
            timeline.append((_naive(b["event_starts_at"]), 1, b))
    for e in events:
        timeline.append((e.date, 0, e))
    timeline.sort(key=lambda t: (t[0], t[1], t[2]["bout_id"] if t[1] else 0))

    holders: dict[tuple[str, str], Reign] = {}  # (division, belt) -> current reign
    reigns: list[Reign] = []

    def end(key: tuple[str, str], at: datetime, reason: str, bout_id: int | None = None) -> None:
        r = holders.pop(key, None)
        if r:
            r.ended_at, r.end_reason, r.ended_bout_id = at, reason, bout_id

    def start(division: str, belt: str, fid: int, name: str, at: datetime, bout_id: int | None, how: str) -> Reign:
        r = Reign(division, belt, fid, name, at, bout_id, how, last_title_win_at=at if bout_id else None)
        if bout_id:
            r.title_fights.append(bout_id)
        holders[(division, belt)] = r
        reigns.append(r)
        return r

    names: dict[str, int] = {}
    for _, is_bout, item in timeline:
        if is_bout:
            names.setdefault(item["fighter_a_name"].casefold(), item["fighter_a_id"])
            names.setdefault(item["fighter_b_name"].casefold(), item["fighter_b_id"])

    for at, is_bout, item in timeline:
        if not is_bout:
            e: TitleEvent = item
            key = (e.division_slug, e.belt)
            r = holders.get(key)
            if e.event_type == "awarded":
                if r is not None or e.fighter_name.casefold() not in names:
                    raise ValueError(f"curated award on {e.date:%Y-%m-%d}: {e.fighter_name} cannot be awarded the "
                                     f"{e.division_slug} {e.belt} title (holder: {r.fighter_name if r else 'none'}, "
                                     f"known fighter: {e.fighter_name.casefold() in names})")
                start(e.division_slug, e.belt, names[e.fighter_name.casefold()], e.fighter_name, at, None, "awarded")
                continue
            if r is None or r.fighter_name.casefold() != e.fighter_name.casefold():
                raise ValueError(f"curated {e.event_type} on {e.date:%Y-%m-%d}: {e.fighter_name} does not hold the "
                                 f"{e.division_slug} {e.belt} title then (holder: {r.fighter_name if r else 'none'})")
            if e.event_type == "promoted":
                end(key, at, "promoted")
                end((e.division_slug, "undisputed"), at, "vacated")  # only if the source missed the vacancy
                start(e.division_slug, "undisputed", r.fighter_id, r.fighter_name, at, None, "promoted")
            else:
                end(key, at, e.event_type)
            continue

        b = item
        division, belt = b["division_slug"], b["kind"]
        fighters = {b["fighter_a_id"]: b["fighter_a_name"], b["fighter_b_id"]: b["fighter_b_name"]}
        winner = b["winner_fighter_id"] if b["outcome"] in ("a_win", "b_win") else None
        undisputed, interim = holders.get((division, "undisputed")), holders.get((division, "interim"))

        if belt == "undisputed":
            champ = undisputed
            if champ and champ.fighter_id not in fighters:
                end((division, "undisputed"), at, "unrecorded")
                champ = None
            if interim and interim.fighter_id in fighters:  # unification bout
                if winner == interim.fighter_id:
                    end((division, "interim"), at, "unified", b["bout_id"])
                else:
                    end((division, "interim"), at, "lost", b["bout_id"])
        else:  # interim
            champ = interim
            if champ and champ.fighter_id not in fighters:
                end((division, "interim"), at, "unrecorded")
                champ = None

        if champ:
            champ.title_fights.append(b["bout_id"])
            if winner == champ.fighter_id:
                champ.defences += 1
                champ.last_title_win_at = at
            elif winner is not None:
                end((division, belt), at, "lost", b["bout_id"])
                start(division, belt, winner, fighters[winner], at, b["bout_id"], "title_fight")
            # draw or no contest: the champion keeps the title, no defence counted
        elif winner is not None:
            start(division, belt, winner, fighters[winner], at, b["bout_id"], "title_fight")
    return reigns
