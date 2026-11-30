# Ingestion Design: UFCalendar Fight API

Status: agreed 2026-10-30. Phase 1 (fighter stats foundation).

## Source
- UFCalendar Fight API, `https://api.ufcalendar.com/v1`, bearer key in `.env` as `UFCAL_KEY`.
- Spec: `docs/ufcalendar-openapi.json`. Terms: https://www.ufcalendar.com/developers/terms
- Usage rules: display and analysis only, no redistribution of the raw dataset, keep a visible "Data by UFCalendar" link in the app.
- Plans: Free = 1,000 requests/month, 10 requests/minute. Hobby = 30,000/month, 60/minute (one paid month planned for the backfill).

## Scope
- Organisations are a config list. Start with `ufc`, then add `pfl`, `oktagon`, `rizin` (and `bkfc` only if wanted; it is bare-knuckle boxing, not MMA).
- Include Dana White's Contender Series (comes under `org=ufc`). Ingest raw; flag in silver later (e.g. `is_official_ufc`).

## What to pull
Per organisation:
1. `GET /events?org={org}&status=completed` (cursor pagination via `meta.pagination.next_cursor` / `has_more`)
2. `GET /events/{slug}` per event: card, fight IDs, results
3. `GET /events/{slug}/odds` per event: consensus odds for every fight on the card (1 call per event)
4. `GET /fights/{id}/rounds` per fight: fight totals plus round-by-round stats (so `/stats` is not needed)
5. `GET /fighters/{slug}` per unique fighter

Boards (with `--boards`, set on the scheduled incremental job since 2026-11-30), at most once a day:
6. `GET /champions`: current champions of every launch org (1 call). In practice the source fills it for UFC and
   OKTAGON only (plus BKFC, which is dropped in silver); PFL and RIZIN have no champion rows.
7. `GET /rankings/{org}` for UFC, PFL and OKTAGON: the current official board (RIZIN has none).
About 4 requests per run, around 40 a month. The stored ETag is sent; a 304 writes no file.

Not now: scorecards, predictions, rankings history (the API's `?date=` time machine).

## Landing layout
One JSON file per API response in the Unity Catalog volume:

```
/Volumes/mma/raw/landing/ufcalendar/{endpoint}/ingest_date=YYYY-MM-DD/{id}.json
```

`{endpoint}` is one of `events_list`, `event`, `event_odds`, `fight_rounds`, `fighter`, `champions` (file
`all.json`) or `rankings` (file `{org}.json`). Each file wraps the response:

```json
{
  "request_url": "...",
  "fetched_at": "2026-10-30T08:00:00Z",
  "http_status": 200,
  "response": { ... }
}
```

Raw files are never modified. Cleaning (title typos, sponsor prefixes, nulls) happens downstream in silver.

## Incremental logic
- A manifest JSON in the volume (`/Volumes/mma/raw/landing/ufcalendar/_manifest.json`) records fetched IDs per endpoint with `fetched_at`.
- Each run: fetch anything not in the manifest, plus re-fetch events and their fights/odds from the last 14 days (results can change on official review).
- Downstream deduplicates on the natural key, latest `fetched_at` wins.
- Create volume folders before uploading (`fs cp` / SDK uploads fail if the parent folder is missing).

## Guardrails
- Client-side rate limit below the plan's per-minute limit; retries with exponential backoff on 429 and 5xx.
- Request budget cap per run (configurable); stop cleanly and save the manifest before hitting it.
- Dry-run mode that reports how many requests a run would make without calling the API.
- Log every request (endpoint, status, latency) to a local log file and a run summary (requests used, files written, errors).
- Never print or log the API key or Databricks credentials.

## Where it runs
- Updated 2026-10-30: Databricks serverless jobs, defined in `databricks.yml` (Asset Bundle). Serverless can reach `api.ufcalendar.com` (tested). The key is read from secret scope `mma`, key `ufcal_key`, and files are written straight to the volume path.
  - `ufcalendar-incremental`: 10 most recent events per org, every third day at 06:00 Amsterdam. Orgs, budget and rpm are bundle variables (Hobby: four orgs, budget 600, 55/min; free plan: `ufc`, 100, 8/min).
  - `ufcalendar-backfill`: orgs in priority order (UFC first) and budget as job parameters, 3,000 requests per run (about 1 hour), daily 14:00 schedule deployed PAUSED. Refuses to run below 30,000 requests/month.
- Fallback: the same code from the laptop with the CLI profile `mma` (OAuth U2M) and `.env`.
- A lock file (`_lock.json`) in the landing folder stops two runs writing the manifest at once.

## Build order
1. Build and test on the free plan against ~10 recent UFC events.
2. Validate files land correctly and the manifest works across two runs (second run should fetch almost nothing).
3. Dry-run the full backfill to get a request count.
4. Upgrade to Hobby for one month, run the backfill, then downgrade.

## Backfill estimate (2026-10-30)
From `python -m ingestion.ufcalendar.estimate_backfill` (60 requests; report in `logs/`). Exact event and bout counts come from `/stats/years/{year}`; fighters are an upper bound from the API's ~4.5k figure.

| Org | Events | Bouts | Requests (list + event + odds + rounds) |
|---|---|---|---|
| UFC | 889 | 9,367 | 9 + 879 + 879 + 9,271 |
| PFL | 138 | 1,330 | 2 + 138 + 138 + 1,330 |
| OKTAGON | 136 | 1,241 | 2 + 136 + 136 + 1,241 |
| RIZIN | 83 | 894 | 1 + 83 + 83 + 894 |

Plus up to 4,308 fighters. Total about 19,500 requests: fits one Hobby month (30,000) with about 10,000 to spare, roughly 6 hours at 55 requests/minute.

Coverage probes: UFC has round stats back to UFC 1 (1993); priced odds are absent in 2005 and present by 2015. The earliest PFL (2017), OKTAGON (2016) and RIZIN (2015) cards have no round stats or odds. Skipping those eras would save requests, but coverage start dates are unknown and the Hobby month has headroom, so fetch everything.

Actual (2026-11-22): the full backfill took 19,936 requests over three runs: 14 list pages, 1,263 events, 1,263 odds, 13,090 round-stat fetches and 5,322 fighters. The fighter count beat the 4,308 "upper bound", so the API's ~4.5k fighter figure does not cover every fighter id that appears on these four orgs' cards (reason unconfirmed).
