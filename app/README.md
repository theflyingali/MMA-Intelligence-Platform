# Phase 1 dashboard (Streamlit)

Fighter search and profiles, official rankings, an event browser with full results, fight stats, champions and
UFC title history, organised one organisation at a time (or all). Visual first: event and fight cards, a fighter hero with record bar and recent form,
method and percentile bars, a tale of the tape with mirrored stat bars, and a reign timeline per division.
Reads only `mma.silver` through the Databricks SQL Statement Execution API, hosted outside Databricks
(Streamlit Community Cloud) so viewers need no workspace account. Data by [UFCalendar](https://www.ufcalendar.com).

| File | What it does |
|---|---|
| `streamlit_app.py` | Pages and layout. Navigation is in the URL (`?view=fighters&org=pfl`, `?view=fighter&id=397`) |
| `db.py` | Read-only SQL client: OAuth M2M or a dev token, named parameters, row and time caps, safe errors |
| `queries.py` | All SQL. Each query is a key lookup or a capped scan of a small table |
| `display.py` | Pure display rules (corners, results, nulls, escaping, search); tested in `tests/test_app_display.py` |
| `visuals.py` | Pure HTML components (event and bout cards, fighter hero, bars, meters, reign timeline); tested in `tests/test_app_visuals.py` |
| `style.css` | All styles; the theme (dark, gold accent, fonts) is in `.streamlit/config.toml` |

## Rules the app enforces
- **Corners:** winners are listed first everywhere; corner colours are never shown. Visuals colour the winner's
  side gold and the other side slate, never red or blue. Corner order is shown
  only for undecided bouts where `corner_reliable` is true, with a note that corner A is not a performance stat.
- **Photos:** only UFCalendar's Wikimedia Commons / CC photos, each shown with its photographer, licence and
  source link (a licence requirement); a photo without that credit is not shown, and fighters without one get
  their initials. The photo is drawn over the initials, so a photo that fails to load shows the initials. Credits are
  not printed next to photos: each photo's credit is its hover text, and the full list (fighter, photographer,
  licence, source) is the "Photo credits" section of About the data, linked from every page's footer. Never photos from ESPN, Tapology, UFC or
  other sites (copyrighted).
- **Method colours:** finishes are vivid (KO/TKO ember 👊, submission violet 🔒), a decision is neutral grey ⚖️
  (it went the distance), other results slate. Icons mean colour is never the only cue; red, blue and gold are
  kept for losses, corners (never shown) and winners or titles.
- **Organisations:** Events, Fighters and Champions show one organisation at a time, or all (`?org=ufc`). Contender
  Series is not an organisation: it is part of the UFC view, its events have outlined cards, and a switch hides it
  (`&dwcs=0`). Fighter, fight and event pages are not filtered (fighters move between promotions). Old links with
  `?orgs=` still resolve.
- **Rankings and champions:** rankings are the official boards (UFC, PFL, OKTAGON; RIZIN has none). Current
  champions come from `title_reign` for the UFC and from the official board (`champion`) for OKTAGON. The source
  publishes no current PFL or RIZIN champions, so their Champions view shows the latest title fight in each
  division, labelled as such, never as "champion".
- **UFCalendar terms:** "Data by UFCalendar" on every page; tables are static HTML, so there is no CSV
  download; no bulk export; bronze and raw payloads are never read.
- **Data caveats:** cancelled events and bouts are hidden; nulls show as a dash or "Unknown"; the one bout with outcome `unknown` shows as "Result unknown".
- **Titles:** title bouts are labelled from `title_kind` (title fight, interim, superfight, tournament final),
  never `is_title`. The Champions page (`?view=champions&division=middleweight`) and the profile badge and
  title history read `title_reign`, which is UFC only; with the UFC deselected the page says so. Current champions
  are cards, split into men's and women's divisions, sorted with a column dropdown and an order toggle (in place,
  kept in the URL as `&sort=days&dir=desc`; widgets rather than header links, so there is no page reload). Each
  current champion's last fight (any organisation) comes from one small query (`CHAMPION_LAST_FIGHTS`, about a
  dozen rows).
- **Redeploys:** the entry script reloads `display`, `queries` and `visuals` on every run, and reads `style.css` on
  every run, because Streamlit keeps imported modules cached across a redeploy (see `docs/learning-log.md`,
  2026-11-29). `db` is deliberately not reloaded.
- **Warehouse load:** every result is cached for 6 hours. Shared frames (fighter list, about 5,300 rows; event
  list, about 1,260; title reigns, about 170; champions' last fights and photos; the career-average distribution,
  one row; freshness) load once per cache period for all viewers and are filtered in the session, so typing never
  queries. Page-specific lookups are small key lookups: at most 4 for a fighter, 3 for a fight, 1 for an event, 1 per
  organisation for recent title fights. Rankings (about 400 rows) and board champions (about 20) are shared frames
  too, loaded best effort: if they fail, that section is left out and the page still works.
  Queries are capped by `LIMIT` and cancelled after 90 s.
- **Career-average bars** show where a fighter ranks among fighters with at least 5 bouts of stats
  (`STAT_PERCENTILES`, 99 quantiles per stat); below 5 bouts the value is shown without a bar.

## Run locally
```bash
pip install -r app/requirements.txt
export DATABRICKS_WAREHOUSE_ID=<warehouse id>   # DATABRICKS_HOST and DATABRICKS_TOKEN from .env
streamlit run app/streamlit_app.py              # run from the repo root so .streamlit/config.toml applies
```
A local `.streamlit/secrets.toml` (gitignored) works too; see `secrets.toml.example`. Locally the app may use
your own token; the deployed app must use the read-only service principal.

Tests: `python -m pytest tests/test_app_display.py tests/test_app_visuals.py tests/test_app_db.py -q`.

## Deploy to Streamlit Community Cloud
1. **Service principal** (once): `mma-dashboard-reader`, with only `USE CATALOG mma`, `USE SCHEMA mma.silver`,
   `SELECT ON SCHEMA mma.silver`, the Databricks SQL access entitlement, and Can use on the warehouse.
   Create an OAuth secret for it. Check it cannot read `mma.bronze` before going further.
2. **Repository access:** Community Cloud needs GitHub access to the repo. The repo is private; keep it so
   until the `data-snapshots` branch is deleted (UFCalendar terms).
3. **New app:** repository `theflyingali/MMA-Intelligence-Platform`, branch `main` (after merge), main file
   `app/streamlit_app.py`, Python 3.11 or later. Dependencies come from `app/requirements.txt`.
4. **Secrets** (app settings, never in Git): `DATABRICKS_HOST`, `DATABRICKS_WAREHOUSE_ID`,
   `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`. Do not set `DATABRICKS_TOKEN` there.
5. **Smoke test:** events page, an event card, a fighter (`?view=fighter&id=397`), a fight with and without
   round stats (`?view=fight&id=93886`, `?view=fight&id=67800`), and the UFCalendar link in the footer.
6. **Access:** the app is public by default. Start by inviting viewers only (Community Cloud sharing settings),
   then open it up.
7. **After go-live:** watch the logs (`mma_app.db` prints one line per statement with rows and seconds) and
   the warehouse query history for unexpected load; rotate the OAuth secret before it expires.
