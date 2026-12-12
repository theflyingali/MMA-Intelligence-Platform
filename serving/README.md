# mma.serving: views for the "ask the stats" agent

Status: **views created 2026-12-12** in `mma.serving` (over `mma.silver`) and `mma.eval_20261129_serving` (over the
eval snapshot), owner approved. Grants and the agent's service principal: not yet (`grants.sql`). Plan in
`docs/decisions.md` (2026-12-12).

The agent queries these views instead of `mma.silver`. The data rules live in the views, so a query cannot
forget them, and the agent's principal can read the views and nothing else.

| View | One row per | Rules built in |
|---|---|---|
| `fights` | fought bout | cancelled bouts and events out; `promotion` ('ufc' is official UFC, 'contender_series' separate); `is_title_fight` from `title_kind`; corners null where unreliable; `is_decided`, `is_finish`; fight time in seconds and minutes |
| `fighter_fights` | fighter per fought bout | as `fights`; `corner` null where unreliable; `won_by_finish`, `lost_by_finish` |
| `fighters` | fighter | `age_years` null without a date of birth; UFC record counted from bouts; `is_current_ufc` (last 18 months, latest bout in the official UFC); `meets_ufc_fight_minimum` (10) |
| `ufc_career_stats` | fighter | totals from round stats in official UFC bouts with sample sizes; takedown accuracy and defence null below 30 attempts |
| `win_streaks` | streak | losses and draws end a streak, no contests are skipped; per promotion; `is_ongoing`, `is_current` |
| `title_reigns` | UFC title reign | `is_current`, `reign_days` |
| `events` | event | cancelled events out; no sponsor or source title fields |
| `fight_odds` | bout with closing odds | favourite and underdog by decimal odds, `favourite_won` for decided bouts, pick'ems flagged; market data only |
| `round_stats` | fighter per round | bout context, cancelled out |

Not included yet: rankings and champion boards (`silver.ranking`, `silver.champion` are newer than the eval
snapshot), and records from the source profile (`fighter_record`).

```bash
python -m serving.build print --source mma.silver --target mma.serving     # show the DDL
python -m serving.build check --source mma.eval_20261129                    # read-only check, creates nothing
python -m serving.build apply --source mma.silver --target mma.serving      # owner, after approval
```

`check` (run 2026-12-12 on `eval_20261129`): all 9 views run, and 12 eval questions answered from the views
(q004, q005, q009, q016, q033, q050, h01, h02, h06, h07, h09, h11) match their reference answers.

Grants: `grants.sql` (a new agent service principal with `SELECT` on `mma.serving` only).
