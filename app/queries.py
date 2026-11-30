"""SQL for the dashboard. Read-only, parameterised, and small: every query is a key lookup or a capped scan
of a table under 60k rows. Only `mma.silver` is read (catalog and schema are set by the client).

Corner columns (`fighter_a_*`, `fighter_b_*`, `corner_reliable`) are selected only to work out the
opponent and to decide whether corner order may be shown; see `display.py`.
"""

# One row per fighter with the organisations they fought in ('dwcs' kept apart from 'ufc').
# About 5,300 rows, loaded once per cache period so search never queries per keystroke.
FIGHTER_INDEX = """
SELECT f.fighter_id, f.name, f.nickname, f.country_code,
       array_join(array_sort(collect_set(CASE WHEN fb.is_contender_series THEN 'dwcs' ELSE fb.org END)), ',') AS orgs,
       count(fb.bout_id) AS bouts,
       max(fb.event_starts_at) AS last_bout_at
FROM fighter f
LEFT JOIN fighter_bout fb ON fb.fighter_id = f.fighter_id
GROUP BY f.fighter_id, f.name, f.nickname, f.country_code
LIMIT 20000
"""

# Events, without those the source marks completed but whose title says cancelled or postponed.
EVENTS = """
SELECT e.event_id, e.org, e.title_clean, e.starts_at, e.venue_name, e.venue_city, e.venue_country,
       e.is_contender_series, e.is_official_ufc, e.is_ppv, coalesce(b.played, 0) AS played_bouts
FROM event e
LEFT JOIN (SELECT event_id, count(*) AS played FROM bout WHERE outcome <> 'cancelled' GROUP BY event_id) b
  ON b.event_id = e.event_id
WHERE NOT coalesce(e.title_says_cancelled, false)
ORDER BY e.starts_at DESC
LIMIT 5000
"""

EVENT_BOUTS = """
SELECT b.bout_id, b.ordering, b.card_section, b.sport, b.weight_class, b.is_title, b.title_kind, b.is_main,
       b.scheduled_rounds, b.outcome, b.fighter_a_id, b.fighter_a_name, b.fighter_b_id, b.fighter_b_name,
       b.winner_fighter_id, b.method, b.method_normalized, b.finish_detail, b.end_round, b.end_time,
       b.bonus, b.corner_reliable, rs.fight_id IS NOT NULL AS has_round_stats
FROM bout b
LEFT JOIN (SELECT DISTINCT fight_id FROM round_stats
           WHERE fight_id IN (SELECT bout_id FROM bout WHERE event_id = :event_id)) rs
  ON rs.fight_id = b.bout_id
WHERE b.event_id = :event_id
ORDER BY b.ordering, b.bout_id
LIMIT 200
"""

FIGHTER = """
SELECT fighter_id, name, nickname, nationality, country_code, height_cm, reach_cm, weight_lbs, stance, dob,
       team, birthplace,
       pro_mma_wins, pro_mma_losses, pro_mma_draws, pro_mma_no_contests,
       ufc_wins, ufc_losses, ufc_draws, ufc_no_contests,
       slpm, str_acc, sapm, str_def, td_avg, td_acc, td_def, sub_avg, stats_bouts
FROM fighter
WHERE fighter_id = :fighter_id
"""

FIGHTER_RECORDS = """
SELECT record_type, wins, losses, draws, no_contests
FROM fighter_record
WHERE fighter_id = :fighter_id
ORDER BY record_type
LIMIT 50
"""

# Read from `bout`, not `fighter_bout`, so the one bout with outcome 'unknown' (which fighter_bout leaves
# out) still appears, and names and method come without extra joins.
FIGHTER_HISTORY = """
SELECT b.bout_id, b.event_id, e.title_clean AS event_title, b.org, b.is_contender_series, b.event_starts_at,
       b.sport, b.weight_class, b.is_title, b.title_kind, b.outcome, b.fighter_a_id, b.fighter_a_name, b.fighter_b_id,
       b.fighter_b_name, b.winner_fighter_id, b.method, b.method_normalized, b.finish_detail, b.end_round,
       b.end_time
FROM bout b
LEFT JOIN event e ON e.event_id = b.event_id
WHERE (b.fighter_a_id = :fighter_id OR b.fighter_b_id = :fighter_id) AND b.outcome <> 'cancelled'
ORDER BY b.event_starts_at DESC, b.ordering
LIMIT 500
"""

FIGHT = """
SELECT b.bout_id, b.event_id, e.title_clean AS event_title, b.org, b.is_contender_series, b.event_starts_at,
       e.venue_city, e.venue_country, b.sport, b.weight_class, b.is_title, b.title_kind, b.is_main, b.scheduled_rounds,
       b.outcome, b.fighter_a_id, b.fighter_a_name, b.fighter_b_id, b.fighter_b_name, b.winner_fighter_id,
       b.method, b.method_normalized, b.finish_detail, b.end_round, b.end_time, b.referee, b.bonus,
       b.corner_reliable
FROM bout b
LEFT JOIN event e ON e.event_id = b.event_id
WHERE b.bout_id = :bout_id
"""

ROUND_STATS = """
SELECT round_number, fighter_id, knockdowns, sig_strikes_landed, sig_strikes_attempted,
       total_strikes_landed, total_strikes_attempted, takedowns_landed, takedowns_attempted,
       submission_attempts, reversals, control_time_sec,
       head_landed, head_attempted, body_landed, body_attempted, leg_landed, leg_attempted
FROM round_stats
WHERE fight_id = :bout_id
ORDER BY round_number, fighter_position
LIMIT 100
"""

# When the source was last fetched, for the "data last updated" note in the footer. One row.
FRESHNESS = """
SELECT max(fetched_at) AS fetched_at
FROM event
"""

# The first fighter photo that carries its credit (artist and licence must be shown with it, CC terms).
FIGHTER_IMAGE = """
SELECT url, width, height, license, license_url, artist, source_page
FROM fighter_image
WHERE fighter_id = :fighter_id AND artist IS NOT NULL AND license IS NOT NULL
ORDER BY position
LIMIT 1
"""

# Every UFC title reign (about 170 rows), loaded once per cache period: the Champions page and the profile
# badge and title history all filter this frame, so a profile costs no extra statement once it is cached.
TITLE_REIGNS = """
SELECT reign_id, org, division_slug, belt, reign_number, fighter_id, fighter_name, won_on, won_bout_id, won_how,
       defences, title_fights, ended_on, ended_bout_id, end_reason
FROM title_reign
ORDER BY division_slug, belt, won_on
LIMIT 2000
"""

# The latest played bout of each current champion (any organisation), for the "Last fight" column on the
# Champions page. One row per current reign holder: about a dozen rows.
CHAMPION_LAST_FIGHTS = """
SELECT champion_id, bout_id, event_starts_at, outcome, fighter_a_id, fighter_a_name, fighter_b_id, fighter_b_name,
       winner_fighter_id, method, method_normalized, finish_detail, title_kind
FROM (
  SELECT c.fighter_id AS champion_id, b.*,
         row_number() OVER (PARTITION BY c.fighter_id ORDER BY b.event_starts_at DESC, b.ordering DESC) AS rn
  FROM (SELECT DISTINCT fighter_id FROM title_reign WHERE ended_on IS NULL) c
  JOIN bout b ON c.fighter_id IN (b.fighter_a_id, b.fighter_b_id)
  WHERE b.outcome <> 'cancelled'
) t
WHERE rn = 1
LIMIT 100
"""

# Fighter photos (first credited image each) for the current champions' cards. About a dozen rows.
CHAMPION_IMAGES = """
SELECT fighter_id, url, license, license_url, artist, source_page
FROM (
  SELECT i.*, row_number() OVER (PARTITION BY i.fighter_id ORDER BY i.position) AS rn
  FROM fighter_image i
  WHERE i.fighter_id IN (SELECT DISTINCT fighter_id FROM title_reign WHERE ended_on IS NULL)
    AND i.artist IS NOT NULL AND i.license IS NOT NULL
) t
WHERE rn = 1
LIMIT 100
"""

# Both fighters of one bout for the fight page's tale of the tape, each with their first credited photo.
# Two rows; ids that are unknown are passed as -1.
FIGHT_FIGHTERS = """
SELECT f.fighter_id, f.name, f.country_code, f.height_cm, f.reach_cm, f.stance, f.dob,
       i.url, i.license, i.license_url, i.artist, i.source_page
FROM fighter f
LEFT JOIN (
  SELECT fighter_id, url, license, license_url, artist, source_page,
         row_number() OVER (PARTITION BY fighter_id ORDER BY position) AS rn
  FROM fighter_image
  WHERE fighter_id IN (:fighter_a, :fighter_b) AND artist IS NOT NULL AND license IS NOT NULL
) i ON i.fighter_id = f.fighter_id AND i.rn = 1
WHERE f.fighter_id IN (:fighter_a, :fighter_b)
"""

# Distribution of the career averages (99 quantiles per stat) over fighters with at least 5 bouts of stats, so a
# profile can say "better than 72% of fighters". One row, loaded once per cache period.
STAT_PERCENTILE_MIN_BOUTS = 5
_QUANTILES = ", ".join(f"{i / 100:.2f}" for i in range(1, 100))
STAT_PERCENTILES = (
    "SELECT count(*) AS fighters, "
    + ", ".join(f"percentile_approx({c}, array({_QUANTILES})) AS {c}"
                for c in ("slpm", "str_acc", "sapm", "str_def", "td_avg", "td_acc", "td_def", "sub_avg"))
    + f" FROM fighter WHERE stats_bouts >= {STAT_PERCENTILE_MIN_BOUTS}"
)
