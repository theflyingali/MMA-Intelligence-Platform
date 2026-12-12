-- mma.serving: read-only views for the "ask the stats" agent, with the data rules built in.
-- Created 2026-12-12 (mma.serving, mma.eval_20261129_serving). Rendered by serving/build.py: $source is the silver schema
-- (mma.silver, or an eval snapshot such as mma.eval_20261129) and each block becomes
-- CREATE OR REPLACE VIEW <target>.<name> COMMENT '<comment>' AS <body>.
--
-- Rules built in (docs/decisions.md and the owner's eval decisions):
--   promotion      'ufc' is the official UFC only; the Contender Series is its own 'contender_series'
--   cancelled      cancelled bouts and events listed as completed but titled cancelled are left out
--   title fights   undisputed, interim and superfight only; TUF and tournament finals are not title fights
--   corners        corner columns are null wherever the source's corner order is not reliable
--   no contests    neither end nor extend a win streak; left out of win rates (is_decided)
--   current        fought in the last 18 months, with no later bout in another promotion
--   minimums       takedown shares null below 30 attempts; per-fighter rankings flag 10 official UFC fights
--   durations      fight time in seconds and minutes
-- Block format: a line "-- view: <name> | <comment>", then the SELECT. Names avoid the words the eval harness
-- blocks (raw, bronze, landing).

-- view: fights | One row per fought bout (cancelled bouts and events left out). fighter_1 and fighter_2 are listing order only; use winner and loser, or the corner columns where corner_reliable.
SELECT
  b.bout_id, b.event_id, e.title_clean AS event_name, date(b.event_starts_at) AS fight_date, b.event_starts_at,
  CASE WHEN b.org = 'ufc' AND b.is_contender_series THEN 'contender_series' ELSE b.org END AS promotion,
  b.org = 'ufc' AND NOT b.is_contender_series AS is_official_ufc,
  b.division_slug AS division, b.weight_class,
  coalesce(b.title_kind IN ('undisputed', 'interim', 'superfight'), false) AS is_title_fight, b.title_kind,
  b.is_main AS is_main_event, b.card_section, b.scheduled_rounds,
  CASE b.outcome WHEN 'a_win' THEN 'win' WHEN 'b_win' THEN 'win' ELSE b.outcome END AS outcome,
  b.outcome IN ('a_win', 'b_win') AS is_decided,
  b.winner_fighter_id AS winner_id, w.name AS winner_name, b.loser_fighter_id AS loser_id, l.name AS loser_name,
  b.fighter_a_id AS fighter_1_id, b.fighter_a_name AS fighter_1_name, b.fighter_b_id AS fighter_2_id, b.fighter_b_name AS fighter_2_name,
  b.method, b.method_normalized AS method_group,
  b.outcome IN ('a_win', 'b_win') AND b.method_normalized IN ('ko_tko', 'submission') AS is_finish,
  b.finish_detail, b.end_round, b.end_time,
  (b.end_round - 1) * 300 + b.end_time_seconds AS fight_seconds,
  round(((b.end_round - 1) * 300 + b.end_time_seconds) / 60, 2) AS fight_minutes,
  b.referee, b.bonus, b.corner_reliable,
  CASE WHEN b.corner_reliable THEN b.fighter_a_id END AS corner_a_id,
  CASE WHEN b.corner_reliable THEN b.fighter_a_name END AS corner_a_name,
  CASE WHEN b.corner_reliable THEN b.fighter_b_id END AS corner_b_id,
  CASE WHEN b.corner_reliable THEN b.fighter_b_name END AS corner_b_name
FROM $source.bout b
JOIN $source.event e ON e.event_id = b.event_id
LEFT JOIN $source.fighter w ON w.fighter_id = b.winner_fighter_id
LEFT JOIN $source.fighter l ON l.fighter_id = b.loser_fighter_id
WHERE b.outcome <> 'cancelled' AND NOT coalesce(e.title_says_cancelled, false);

-- view: fighter_fights | One row per fighter per fought bout: the best view for records, streaks and counts. corner is null where the corner order is not reliable.
SELECT
  fb.fighter_id, f.name AS fighter_name, fb.opponent_id, o.name AS opponent_name,
  fb.bout_id, fb.event_id, e.title_clean AS event_name, date(fb.event_starts_at) AS fight_date, fb.event_starts_at,
  CASE WHEN fb.org = 'ufc' AND fb.is_contender_series THEN 'contender_series' ELSE fb.org END AS promotion,
  fb.org = 'ufc' AND NOT fb.is_contender_series AS is_official_ufc,
  b.division_slug AS division, fb.weight_class,
  fb.result, fb.result IN ('win', 'loss') AS is_decided,
  b.method, fb.method_normalized AS method_group,
  fb.result = 'win' AND fb.method_normalized IN ('ko_tko', 'submission') AS won_by_finish,
  fb.result = 'loss' AND fb.method_normalized IN ('ko_tko', 'submission') AS lost_by_finish,
  coalesce(fb.title_kind IN ('undisputed', 'interim', 'superfight'), false) AS is_title_fight, fb.title_kind,
  fb.is_main AS is_main_event, fb.scheduled_rounds, fb.end_round,
  (fb.end_round - 1) * 300 + fb.end_time_seconds AS fight_seconds,
  round(((fb.end_round - 1) * 300 + fb.end_time_seconds) / 60, 2) AS fight_minutes,
  fb.corner_reliable, CASE WHEN fb.corner_reliable THEN fb.corner END AS corner
FROM $source.fighter_bout fb
JOIN $source.bout b ON b.bout_id = fb.bout_id
JOIN $source.event e ON e.event_id = fb.event_id
JOIN $source.fighter f ON f.fighter_id = fb.fighter_id
LEFT JOIN $source.fighter o ON o.fighter_id = fb.opponent_id
WHERE NOT coalesce(e.title_says_cancelled, false);

-- view: fighters | One row per fighter: profile, age, records counted from the fights in the data, and whether they are a current UFC fighter (fought in the last 18 months, latest bout in the official UFC). Profile rates (slpm, str_acc, td_def...) are from the source profile; for takedown shares use ufc_career_stats.
WITH fb AS (
  SELECT fighter_id, event_starts_at, result,
         CASE WHEN org = 'ufc' AND is_contender_series THEN 'contender_series' ELSE org END AS promotion
  FROM $source.fighter_bout),
agg AS (
  SELECT fighter_id,
         count(*) AS fights_in_data,
         count_if(promotion = 'ufc') AS ufc_fights,
         count_if(promotion = 'ufc' AND result = 'win') AS ufc_wins,
         count_if(promotion = 'ufc' AND result = 'loss') AS ufc_losses,
         count_if(promotion = 'ufc' AND result = 'draw') AS ufc_draws,
         count_if(promotion = 'ufc' AND result = 'no_contest') AS ufc_no_contests,
         min(CASE WHEN promotion = 'ufc' THEN event_starts_at END) AS first_ufc_fight_at,
         max(event_starts_at) AS last_fight_at,
         max_by(promotion, event_starts_at) AS last_promotion
  FROM fb GROUP BY fighter_id)
SELECT
  f.fighter_id, f.name, f.nickname, f.nationality, f.country_code, f.dob,
  CASE WHEN f.dob IS NOT NULL THEN floor(months_between(current_date(), f.dob) / 12) END AS age_years,
  f.height_cm, f.height_in, f.reach_cm, f.reach_in, f.weight_lbs, f.stance, f.team, f.birthplace,
  f.pro_mma_wins, f.pro_mma_losses, f.pro_mma_draws, f.pro_mma_no_contests,
  coalesce(a.fights_in_data, 0) AS fights_in_data,
  coalesce(a.ufc_fights, 0) AS ufc_fights, coalesce(a.ufc_wins, 0) AS ufc_wins, coalesce(a.ufc_losses, 0) AS ufc_losses,
  coalesce(a.ufc_draws, 0) AS ufc_draws, coalesce(a.ufc_no_contests, 0) AS ufc_no_contests,
  coalesce(a.ufc_fights, 0) >= 10 AS meets_ufc_fight_minimum,
  date(a.first_ufc_fight_at) AS first_ufc_fight_date, date(a.last_fight_at) AS last_fight_date, a.last_promotion,
  coalesce(a.last_promotion = 'ufc' AND a.last_fight_at >= add_months(current_date(), -18), false) AS is_current_ufc,
  f.slpm, f.str_acc, f.sapm, f.str_def, f.td_avg, f.td_acc, f.td_def, f.sub_avg, f.stats_bouts
FROM $source.fighter f
LEFT JOIN agg a ON a.fighter_id = f.fighter_id;

-- view: ufc_career_stats | Career totals per fighter from round-by-round stats in official UFC bouts, with the sample sizes. takedown_accuracy and takedown_defence are null below 30 attempts; meets_ufc_fight_minimum marks 10 official UFC fights. Some early fights have no round stats.
WITH per_fight AS (
  SELECT r.fight_id, r.fighter_id,
         sum(r.sig_strikes_landed) AS sl, sum(r.sig_strikes_attempted) AS sa,
         sum(r.total_strikes_landed) AS tsl, sum(r.takedowns_landed) AS tl, sum(r.takedowns_attempted) AS ta,
         sum(r.knockdowns) AS kd, sum(r.submission_attempts) AS subs, sum(r.control_time_sec) AS ctrl
  FROM $source.round_stats r
  JOIN $source.bout b ON b.bout_id = r.fight_id
  WHERE b.org = 'ufc' AND NOT b.is_contender_series AND b.outcome <> 'cancelled'
  GROUP BY r.fight_id, r.fighter_id),
paired AS (
  SELECT m.*, o.sl AS sl_against, o.tl AS tl_against, o.ta AS ta_against,
         (b.end_round - 1) * 300 + b.end_time_seconds AS secs
  FROM per_fight m
  JOIN per_fight o ON o.fight_id = m.fight_id AND o.fighter_id <> m.fighter_id
  JOIN $source.bout b ON b.bout_id = m.fight_id),
fights AS (
  SELECT fighter_id, count(*) AS ufc_fights FROM $source.fighter_bout
  WHERE org = 'ufc' AND NOT is_contender_series GROUP BY fighter_id)
SELECT
  p.fighter_id, f.name AS fighter_name, coalesce(n.ufc_fights, 0) AS ufc_fights,
  coalesce(n.ufc_fights, 0) >= 10 AS meets_ufc_fight_minimum,
  count(*) AS fights_with_round_stats, round(sum(p.secs) / 60, 1) AS minutes_with_round_stats,
  sum(p.sl) AS sig_strikes_landed, sum(p.sa) AS sig_strikes_attempted, sum(p.sl_against) AS sig_strikes_absorbed,
  round(sum(p.sl) / nullif(sum(p.sa), 0), 3) AS sig_strike_accuracy,
  round(sum(p.sl) / nullif(sum(p.secs) / 60, 0), 2) AS sig_strikes_landed_per_minute,
  round(sum(p.sl_against) / nullif(sum(p.secs) / 60, 0), 2) AS sig_strikes_absorbed_per_minute,
  sum(p.tsl) AS total_strikes_landed,
  sum(p.tl) AS takedowns_landed, sum(p.ta) AS takedowns_attempted,
  CASE WHEN sum(p.ta) >= 30 THEN round(sum(p.tl) / sum(p.ta), 3) END AS takedown_accuracy,
  sum(p.tl_against) AS takedowns_conceded, sum(p.ta_against) AS takedowns_faced,
  CASE WHEN sum(p.ta_against) >= 30 THEN round(1 - sum(p.tl_against) / sum(p.ta_against), 3) END AS takedown_defence,
  sum(p.kd) AS knockdowns, sum(p.subs) AS submission_attempts, round(sum(p.ctrl) / 60, 1) AS control_minutes
FROM paired p
JOIN $source.fighter f ON f.fighter_id = p.fighter_id
LEFT JOIN fights n ON n.fighter_id = p.fighter_id
GROUP BY p.fighter_id, f.name, n.ufc_fights;

-- view: win_streaks | Every win streak per fighter and promotion ('ufc' is the official UFC only). A loss or draw ends a streak; a no contest neither ends nor extends it. is_ongoing: not ended yet; is_current: ongoing and the fighter is current in that promotion (fought in the last 18 months, no later bout elsewhere).
WITH fb AS (
  SELECT fighter_id, event_starts_at, result,
         CASE WHEN org = 'ufc' AND is_contender_series THEN 'contender_series' ELSE org END AS promotion
  FROM $source.fighter_bout),
latest AS (
  SELECT fighter_id, max(event_starts_at) AS last_at, max_by(promotion, event_starts_at) AS last_promotion
  FROM fb GROUP BY fighter_id),
g AS (
  SELECT *, sum(CASE WHEN result IN ('loss', 'draw') THEN 1 ELSE 0 END)
              OVER (PARTITION BY fighter_id, promotion ORDER BY event_starts_at) AS grp,
            max(event_starts_at) OVER (PARTITION BY fighter_id, promotion) AS last_in_promotion
  FROM fb WHERE result <> 'no_contest'),
s AS (
  SELECT fighter_id, promotion, grp, count(*) AS wins, min(event_starts_at) AS start_at, max(event_starts_at) AS end_at,
         max(last_in_promotion) AS last_in_promotion
  FROM g WHERE result = 'win' GROUP BY fighter_id, promotion, grp)
SELECT
  s.fighter_id, f.name AS fighter_name, s.promotion, s.wins, date(s.start_at) AS start_date, date(s.end_at) AS end_date,
  s.end_at = s.last_in_promotion AS is_ongoing,
  s.end_at = s.last_in_promotion AND l.last_promotion = s.promotion
    AND l.last_at >= add_months(current_date(), -18) AS is_current
FROM s
JOIN $source.fighter f ON f.fighter_id = s.fighter_id
JOIN latest l ON l.fighter_id = s.fighter_id;

-- view: title_reigns | One row per UFC title reign, from title bouts plus a curated list of vacated and stripped titles. is_current: the reign has not ended (ended_on is null).
SELECT
  reign_id, org AS promotion, division_slug AS division, belt, reign_number, fighter_id, fighter_name,
  won_on, won_bout_id, won_how, defences, title_fights, last_title_win_on, ended_on, ended_bout_id, end_reason,
  ended_on IS NULL AS is_current,
  datediff(coalesce(ended_on, current_date()), won_on) AS reign_days
FROM $source.title_reign;

-- view: events | One row per event, cancelled events left out.
SELECT
  event_id, title_clean AS event_name, short_title, numbering,
  CASE WHEN org = 'ufc' AND is_contender_series THEN 'contender_series' ELSE org END AS promotion,
  org = 'ufc' AND NOT is_contender_series AS is_official_ufc,
  starts_at, date(starts_at) AS event_date, status, is_ppv, is_title_card, card_size,
  venue_name, venue_city, venue_region, venue_country, venue_country_code
FROM $source.event
WHERE NOT coalesce(title_says_cancelled, false);

-- view: fight_odds | Betting market data per bout (from 2012): closing favourite and underdog by decimal odds, and whether the favourite won. Market data for analysis, never betting advice.
SELECT
  b.bout_id, b.event_id, date(b.event_starts_at) AS fight_date,
  CASE WHEN b.org = 'ufc' AND b.is_contender_series THEN 'contender_series' ELSE b.org END AS promotion,
  b.org = 'ufc' AND NOT b.is_contender_series AS is_official_ufc,
  coalesce(b.title_kind IN ('undisputed', 'interim', 'superfight'), false) AS is_title_fight,
  o.closing_a_decimal = o.closing_b_decimal AS is_pickem,
  CASE WHEN o.closing_a_decimal < o.closing_b_decimal THEN o.fighter_a_id
       WHEN o.closing_b_decimal < o.closing_a_decimal THEN o.fighter_b_id END AS favourite_id,
  CASE WHEN o.closing_a_decimal < o.closing_b_decimal THEN b.fighter_a_name
       WHEN o.closing_b_decimal < o.closing_a_decimal THEN b.fighter_b_name END AS favourite_name,
  CASE WHEN o.closing_a_decimal < o.closing_b_decimal THEN o.fighter_b_id
       WHEN o.closing_b_decimal < o.closing_a_decimal THEN o.fighter_a_id END AS underdog_id,
  CASE WHEN o.closing_a_decimal < o.closing_b_decimal THEN b.fighter_b_name
       WHEN o.closing_b_decimal < o.closing_a_decimal THEN b.fighter_a_name END AS underdog_name,
  least(o.closing_a_decimal, o.closing_b_decimal) AS favourite_decimal_odds,
  greatest(o.closing_a_decimal, o.closing_b_decimal) AS underdog_decimal_odds,
  b.outcome IN ('a_win', 'b_win') AS is_decided,
  CASE WHEN b.outcome IN ('a_win', 'b_win') AND o.closing_a_decimal <> o.closing_b_decimal
       THEN b.winner_fighter_id = CASE WHEN o.closing_a_decimal < o.closing_b_decimal THEN o.fighter_a_id ELSE o.fighter_b_id END
  END AS favourite_won,
  o.opening_a_decimal, o.opening_b_decimal, o.closing_sources
FROM $source.odds o
JOIN $source.bout b ON b.bout_id = o.fight_id
WHERE b.outcome <> 'cancelled' AND o.closing_a_decimal IS NOT NULL AND o.closing_b_decimal IS NOT NULL;

-- view: round_stats | Round-by-round stats per fighter, with the bout context. Some early fights have none.
SELECT
  r.fight_id AS bout_id, r.round_number, r.fighter_id, f.name AS fighter_name,
  CASE WHEN b.org = 'ufc' AND b.is_contender_series THEN 'contender_series' ELSE b.org END AS promotion,
  b.org = 'ufc' AND NOT b.is_contender_series AS is_official_ufc, date(b.event_starts_at) AS fight_date,
  r.knockdowns, r.sig_strikes_landed, r.sig_strikes_attempted, r.total_strikes_landed, r.total_strikes_attempted,
  r.takedowns_landed, r.takedowns_attempted, r.submission_attempts, r.reversals, r.control_time_sec,
  r.head_landed, r.head_attempted, r.body_landed, r.body_attempted, r.leg_landed, r.leg_attempted,
  r.distance_landed, r.distance_attempted, r.clinch_landed, r.clinch_attempted, r.ground_landed, r.ground_attempted
FROM $source.round_stats r
JOIN $source.bout b ON b.bout_id = r.fight_id
JOIN $source.fighter f ON f.fighter_id = r.fighter_id
WHERE b.outcome <> 'cancelled';
