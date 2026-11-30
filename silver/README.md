# Silver build: bronze to typed, cleaned tables

Reads only the bronze tables (`mma.bronze`, or `mma.bronze_dev` for tests) and writes `mma.silver`
(or `mma.silver_dev`). It never reads the landing volume or calls the API. Bronze keeps the raw
payload, so silver can always be rebuilt (`--full-refresh`).

## Tables
| Table | Grain | Notes |
|---|---|---|
| `event` | event | `title_raw`, `title_clean`, `title_sponsor`, `title_lead_unreviewed`, `is_contender_series`, `is_official_ufc`, `title_says_cancelled`, typed times, venue columns, `card_size` |
| `bout` | bout | Exploded from the card, with `corner_reliable`. `outcome` is `a_win`, `b_win`, `draw`, `no_contest`, `cancelled` or `unknown`; winner and loser ids; method, end round and seconds |
| `fighter_bout` | fighter and bout | Two rows per fought bout (with `corner_reliable`) (win, loss, draw, no contest); cancelled bouts excluded. Best table for "ask the stats" |
| `round_stats` | fight, round, fighter | Typed. The detailed strike and time columns are mostly null today (about 80% in the sample) |
| `odds` | fight | Consensus, opening and closing prices for both sides, fair probability, movement. Props stay in bronze |
| `fighter` | fighter | Inches to cm, `dob` as a date, numeric career stats, power index, UFC and pro MMA records |
| `fighter_record` | fighter and record type | Long format from `records`, which is keyed by type (`pro_mma`, `ufc`, `amateur_mma`, ...) |
| `fighter_image` | fighter and position | Photos from `images` (Wikimedia Commons / CC only, 771 for 340 fighters on 2026-11-26). `artist` and `license` must be shown with the photo; the DQ report counts photos without them (`images_without_credit`) |
| `title_reign` | UFC title reign | One row per undisputed or interim reign: `won_on`, `ended_on` (null while current), `end_reason` (`lost`, `vacated`, `stripped`, `promoted`, `unified`, `current`, or `unrecorded` for a gap), `defences`, `won_how` (`title_fight`, `promoted`, `awarded`). Rebuilt in full on every run from `bout` plus two curated files (below). Dates are the event's local date. Reign length: `datediff(coalesce(ended_on, current_date()), won_on)` |
| `champion` | org and division | Current champions from the official board (UFC and OKTAGON in practice; BKFC dropped). `fighter_id` can be null when the source cannot match the name. Rebuilt in full from bronze on every run |
| `ranking` | org, division and rank | Current official rankings (UFC, PFL, OKTAGON): `rank` (0 = champion), `is_champion`, `movement` against the previous board, `is_new`, `snapshot_date`. Divisions include `mens-pound-for-pound`, `womens-pound-for-pound` and OKTAGON's `pound-for-pound`. Ranks can tie. Rebuilt in full from bronze on every run |

Every row carries `fetched_at` and `_bronze_ingested_at`.

## Cleaning rules
- **Sponsor prefixes:** only `Crypto.com`, `VeChain` and `Polymarket` are stripped (`title_raw` is kept,
  the prefix goes to `title_sponsor`). Other leads before a brand are kept and listed in
  `title_lead_unreviewed`, except known event-name leads (`Noche UFC`, `Road to UFC`, `Super RIZIN`,
  `East PRO Fight - Powered by OKTAGON MMA`). The full history (1,263 titles) was reviewed on
  2026-11-24: only the three sponsors above exist and the report is empty. A new lead appearing in
  the report after a later load means a new sponsor or event name to decide on; add it to
  `KNOWN_SPONSORS` or `KNOWN_NON_SPONSOR_LEADS` in `ufcal_silver/titles.py`.
- **Cancelled events:** the source lists some cancelled or postponed events as `completed` with an
  empty card. `title_says_cancelled` is true when the title says so (English, plus the Czech
  `SE PŘESOUVÁ`): 2 events today (`PFL MENA 8: Khobar (cancelled)`, `OKTAGON PRIME 4`). Filter on it
  when showing event lists.
- **Contender Series:** the slug or the title matches `dwcs` or `contender series` (the two disagree
  on some DWCS Brazil events). `is_official_ufc` is UFC and not Contender Series.
- **Unexpected values** are never guessed: an unrecognised bout status gives `outcome = 'unknown'`,
  counted in the data-quality report.

## Title fights and reigns
- **`title_kind`** on `bout` and `fighter_bout`: `undisputed`, `interim`, `superfight` (1995 to 1996) or
  `tournament_final` (TUF finals, Road to UFC, 1990s one-night tournaments), from the source's raw weight class.
  Use it instead of `is_title`, which is true for all four. Non-UFC title bouts get the same rules but are not
  reviewed yet.
- **Curated files** in `ufcal_silver/data/` (sourced from Wikipedia's list of UFC champions, 2026-11-29):
  `ufc_title_events.csv` holds what the source does not record (vacated, stripped, interim promoted to
  undisputed, awarded at the WEC and Strikeforce mergers); `ufc_title_bout_overrides.csv` corrects title bouts
  the source labels wrongly (one today). Every curated row is checked when silver builds: the named fighter must
  hold that belt on that date, or the build fails. A new vacancy shows up as `title_reigns_unrecorded_end` in the
  data-quality report: add a row to the events file, then run silver (no full refresh needed; an overrides change
  needs one).
- Checked against Wikipedia: all 11 current champions and the top 10 longest reigns match to the day.

## How it stays incremental
A bronze row is processed when silver has nothing built from that key, or bronze's `ingested_at` is
newer than the `_bronze_ingested_at` on the silver rows built from it. A re-fetched event reloads its
bouts, a re-fetched fight its rounds, a re-fetched fighter its records, so rows removed upstream
disappear. Child tables are written first and each parent table last, so a run that stops half way
is simply picked up again. Run silver after bronze has finished.

## Run
Without the Databricks CLI (cloud session or laptop): `python scripts/run_job_once.py silver -- --source-schema=bronze --target-schema=silver --dry-run=true` (see `scripts/README.md`).

A dry run on an up-to-date silver still reports a few changed rows (2026-11-29: 764 fights, 5 odds events).
That is expected: fights whose round data is empty (the played bouts without round stats) and events with no
odds never leave a row in silver, so they are re-checked on every run. It is cheap and harmless.

**Scheduled:** silver runs as task `silver` of the `ufcal-bronze-silver` job (`transform/`), after
bronze, whenever `ufcalendar-incremental` ingests successfully. A third task, `check`, then fails the job
if any `title_reign` ends `unrecorded` (a new vacancy to add to `ufc_title_events.csv`). Any failure
(including a curated title event that no longer matches the bouts) emails the owner. Manual runs and
`full_refresh`: see `transform/README.md`.

Later updates: bronze, then silver; silver reloads only what changed. Use `full_refresh=true` after
changing a cleaning rule.

## Data-quality report (printed every run, nothing is enforced)
Row counts per table, events without bouts, unknown outcomes, played bouts without round stats,
round or odds rows without a bout, card fighters missing from `fighter`, fighters without a date of
birth, sponsor prefixes stripped, and leads for review; ranked fighters and champions with no matching fighter row
(`ranked_without_fighter_row`, 10 on 2026-11-30, mostly PFL; `champions_without_fighter_row`). Missing round stats are expected for old
events and for files still inside bronze's quiet window.

## Known data caveats (found on the full history, 2026-11-23)
- **Corner A is not a real corner in parts of the data.** Share of decided bouts won from corner A,
  by period (checked by year on 2026-11-24): UFC 100% up to 2009 and 54 to 63% from 2010; PFL 99 to 100%
  for 2017 to 2025 and 79% in 2026; RIZIN 100% for 2015 to 2025 and 79% in 2026; OKTAGON 76 to 100% for
  2016 to 2018 and 61 to 70% from 2019. Where it is about 100% the source simply lists the winner first.
  `bout` and `fighter_bout` carry a boolean **`corner_reliable`** (rule in `ufcal_silver/corner.py`: UFC
  from 2010, OKTAGON from 2019, never PFL or RIZIN, unknown orgs false). Use it like this:
  never use `fighter_a`, `corner` or `a_win` as model features (label leakage, even where reliable);
  show corner labels only where `corner_reliable` is true, and winner and loser only elsewhere; even
  where it is reliable corner A wins about 55 to 65% (probably the favourite or higher-ranked fighter;
  unverified), so never present corner win rate as a performance stat. The OKTAGON cutoff is a softer
  break than UFC's and is provisional. The report prints `a_win_share_by_corner_reliable` and a check,
  `corner_reliable_org_years_skewed`, that counts reliable org-years above 80% (should be 0).
- Some events have empty cards at the source (5 of 1,263). Two are cancelled or postponed
  (`title_says_cancelled`); the other three (`OKTAGON TIME` x2, `OKTAGON SUMMER FEST`) are simply empty.
- About 6% of played bouts have no round stats (UFC 1994 to 98, early PFL, OKTAGON and RIZIN years).
- One UFC bout (83820) is a completed split decision with no winner upstream; its outcome is `unknown`.

## Tests
`python -m pytest tests -q` runs the title rules. `tests/test_silver_spark_local.py` runs bronze and
silver end to end on local Spark and Delta (skips without `pyspark` and `delta-spark`; about 4 minutes).
