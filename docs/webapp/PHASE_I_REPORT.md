# Phase I report: teammates' new work merged into the design-system branch (spec 13)

Branch `team-merge-v1`, from `origin/design-system-v1` at **5ec2270** (2026-12-16). The spec named afc42ca; the
branch had moved on by two commits (navigation fixes, the self-learning engine), so the merge starts from the head.
Stacked PR against `design-system-v1`. Dates are 2026-12-16/17, Kerala time.

## 1. Comparison (step 0, re-run 2026-12-16)

`git rev-list --count origin/design-system-v1..origin/<branch>` and `git merge-base --is-ancestor`, after `git fetch --all --prune`:

| Branch | Author | Ahead | Action |
|---|---|---|---|
| `lakshmi-n8n` (8defaf7, 2026-12-15) | Lakshmi | 1 | Merged first, no conflicts |
| `meenakshi-v3` (0b8b057, 2026-12-16) | Meenakshi | 1 (64 files) | Merged second, `--no-ff`, 10 conflicts resolved |
| `meenakshi-v2`, `feature/ex-meenakshi-*`, `lakshmi-v1`, `v2_vinayak`, `main` | | 0 | Already contained |
| `feature/fetch-engine` (55677a5, 2026-10-20) | | 2 | Not merged: the October fetch engine, already in `main` through PR #3 (squashed). Nothing new |
| `lakshmi-new` | Lakshmi | 3 | Not touched (forbidden branch) |

No teammate branch has scheduler changes that are missing here (`git log HEAD..<branch> -- backend/app/scheduling/` is empty for every remote branch).

## 2. History (T1)

```
536fdb5 mhdfaiz  Map home: Start and the "Starts ..." chip hide while a dialog sheet is open
1f37bf4 mhdfaiz  Tests: places-v3 stubs the design-system endpoints; shell waits for the feature list
128dfec mhdfaiz  Reconcile the V3 work with the design-system branch (spec 13 section 5)
1ad907f mhdfaiz  One Google budget: search, import, matching and signal fetch count in the shared ledger
97edc67 mhdfaiz  Learning: a learning run already in the store counts as fresh at start
f29cd52 mhdfaiz  Gem Score: a place without hazard data is ranked with the region's monthly median, not zero
124cb7c mhdfaiz  Realign signals_snapshot.json to data/munnar_pois.json by place name
7275985 mhdfaiz  Merge meenakshi-v3
b86480d mhdfaiz  Merge lakshmi-n8n
0b8b057 meenakshijeevan  Implement ORBiS V3 M1-M4 recommendation features      (her commit, intact)
8defaf7 Lakshmi-krishna-vr  Add GET /api/monitor/targets for the n8n weather workflow   (her commit, intact)
```
No trailers in any message. Nothing squashed or cherry-picked.

## 3. Conflicts in meenakshi-v3, file by file

Ten files conflicted (the spec expected 7; the extra three come from this branch's learning and navigation work).

| File | Resolution |
|---|---|
| `backend/app/main.py` | Union. `_poi_lookup` keeps our lookup (id prefix, then every region file, with `region`) and finds an imported place in her fetched-POI store last. Her signals store, fetched-POI store and `PlacesV3Service` registered after our places budget, place facts and closure hook. One `LearnedPreferences` feeds both her Gem Score (`place_stats_provider`) and the scheduler. |
| `backend/app/services/planner.py` | Both: our `learned` preferences and her `signal_store` / `place_stats_provider` / `fetched_store`. |
| `recommender/shortlist.py` | Her Gem Score term; our learned bonus no longer added there (see 4.4). |
| `app/src/screens/itinerary/PlaceDetails.tsx` | Our refresh button, paused line, refusal text and Google attribution kept; her insights block added below. |
| `app/src/screens/itinerary/ItineraryScreen.tsx` | Her `placeSearch` prop; our app-clock `nowIso` (the route overview needs the time, not only the date). |
| `app/src/screens/screens.css` | Union; her classes use tokens only (checked: `--color-grey`, `--color-card`, `--radius-control`, `--weight-medium` exist in `theme.css`). |
| `shared/runtimeApi.ts`, `shared/mockRuntime.ts` | Union of methods and types (refresh/budget and search/import/insights). |
| `app/tests/shell.mjs` | Our weather stub, her `place_search` in the all-off list. |
| `app/package.json` | Both scripts (`test:e2e:nav`, `test:e2e:places`). |

## 4. Overlaps reconciled (spec section 5)

1. **One Google budget (T5).** `fetch_engine/sources/places_cap.py` is now a thin wrapper over `backend/app/places/budget.py`.
   - Every call from place search, import, `google_match`, `fetch_signals` and `match_google_places` is counted at its price tier against the monthly caps, logged in the ledger, and shown in `GET /api/places/budget`.
   - `PLACES_DAILY_CAP` stays as a daily limit over all Google calls of the day.
   - Searches and imports use the `user_add` trigger. Scripts use `manual_script`, so they are refused once the month passes `PLACES_TIGHT_PCT`.
   - Her search mask asked for `rating` and `userRatingCount`, which made every search Enterprise. It now asks for id, name, location and types only (Text Search Pro); rating comes with the import.
2. **Batch scripts (T6).** `scripts/fetch_signals.py` is a dry run unless `--fetch` is given, and its help and docstring state the cost (Enterprise SKU, monthly cap 700). `match_google_places.py` was already dry-run by default (live needs `--write --live`). Neither runs from the app or a schedule.
3. **Terms (T8).**
   - Search returns only id, name, location and types.
   - The imported place row in Postgres (`fetched_pois`) keeps no Google hours, rating or reviews: name, coordinates, place id and our own derived fields only.
   - Her signal rows carry `expires_at` = fetched + 30 days.
   - Editorial summaries and reviews are never requested (forbidden by `fields.py`).
   - The local (non-Postgres) fetched store is memory only, gone at restart.
   - Gap: in Postgres mode an imported place's Google hours are not kept at all, so it plans with category default hours, while `defaulted` does not list `opening_hours`. See the questions at the end.
4. **One Bayesian rating (T7).** `gem.bayes_rating` calls `planning_facts.smoothed_rating` (same formula, prior 50). Each signal counts once per stage: the shortlist uses the Gem Score (rating as R, learned visits in P); the schedule uses `rating_bonus` and the learned bonus. Documented in the README.
5. **One facts source.** `/api/places/{id}/insights` takes rating, review count, source and age from the same merged place facts as `/api/places/{id}/facts` (`PlacesV3Service.facts_provider`), and her signal row only when no stored fact exists. Season, hazard, learned visits and peak hours are added on top.
6. **Labels (T9).**
   - Demand: "95% seasonal demand (estimated)"; the Discover badges say "Good in Dec (estimated demand)".
   - Hazard: "Low rain hazard, typical for Dec", "High rain hazard, typical for Jul"; the imported season note is prefixed "Typical climate (not a forecast):".
   - The canned reason says "high rain hazard, typical for the month".
7. **Hazard block in plans.** Places the 0.85 block leaves out are named in the plan warnings: "Skipped because of the heavy rain season in July (typical for the month, not a forecast): A, B, C and N more." Must-visits are checked before the block and never blocked. Locks and events act on stored plans, after the shortlist, so they are not affected.
8. **Database (T12).** Her new tables are renamed `orbis_place_signals` and `orbis_place_season` (code, schema, seed script, tests). `fetched_pois` and the learning tables existed before and keep their names. `scripts/apply_orbis_schema.py` now also applies `fetch_engine/schema.sql` (idempotent, nothing dropped); `docs/DEPLOYMENT.md` updated. If `place_signals` / `place_season` were already created in Supabase, they are now unused (not dropped).
9. **Fallbacks.** No key and `RECOMMENDER_MODE=canned`: every plan test runs that way (pytest, flow-backend, nav-sim). `?mock=1`: screens-mock, shell, flow-mock. Live Gemini was not called.
10. **n8n.** `GET /api/monitor/targets` uses the same Open-Meteo fields and place grid as the per-stop weather chip (`conditions/weather.py`), and keeps `X-Monitor-Token`. `monitor/n8n/README.md` now says the built-in loop is the default and n8n optional, and warns that the weather workflow needs `WEATHER_MODE=mock`, which also mocks the app's weather chip.

## 5. Problems found and fixed during the merge

| Problem | Where | Fix |
|---|---|---|
| Discover cards lost their season and hazard badges: 171 of 175 snapshot keys pointed at another place (the snapshot was built from a 175-place local file; the committed one has 190). Her Discover test failed on her own branch too | `data/signals_snapshot.json` | Re-keyed by exact place name. Duplicate names (Jeep Safari, Photo Point, Temple) had identical rows. Punnayar Waterfalls, not in the data, dropped. 174 rows kept |
| 16 Munnar places have no climate signal; with D missing they had no penalty and filled the October top 10 (mean hazard 0.80 vs 0.20 after) | `recommender/gem.py` | Missing D is ranked with the region's monthly median hazard (`month_baseline_hazard`), never for the block |
| Her evaluation test expected 175 places | `tests/recommender/test_gem_m2.py` | Counts the committed data file; a metric may be None when a top 10 has no data |
| The learning refresh recomputed stats on the first plan after a restart, overwriting what the nightly run (or her test) had stored | `learning/affinity.py` | A stored run counts as fresh at start |
| Her `places-v3.mjs` mocks did not know the design-system endpoints (weather, places budget, conditions): console 404s failed 2 checks | `app/tests/places-v3.mjs` | Stubs added |
| Shell check counted the feature list before it rendered (failed once at 390 px, passed on rerun) | `app/tests/shell.mjs` | Waits for the list |
| The map's "Starts Sat 09:00" chip sat on top of an open dialog sheet (title of Discover, rows of the stop sheet); seen in the 390 px screenshots | `app/src/home/home.css` | Start and the chip hide while a dialog sheet is open |
| `backend/app/scheduling/scheduler.py` line 1 was changed on disk at 23:42 by something outside this work (`annotationsdeed`), breaking every import | working tree only | Restored to the committed line, with the user's OK; nothing else in the file differed |

## 6. Tests run (T2, T3, T4, T11)

| Suite | Result |
|---|---|
| pytest after merge 1 | 1060 passed |
| pytest after merge 2 + first fix-ups | 1143 passed (480 + 663) |
| pytest final (`tests/backend` / the rest) | **1154 passed** (491 + 663) |
| `tests/monitor` (targets, T3) | 48 passed |
| New `tests/backend/test_team_merge.py` | 11 passed: ledger tiers, paused month, tight month, daily cap over all calls, dry-run scripts, one rating, insights = facts (unit and API), hazard note, July plan note |
| Shared unit (`dashboard npm run test:unit`) | 70 passed (12 files) |
| App typecheck, dashboard typecheck, `npm run build` | clean |
| `places-v3.mjs` | 4/4 (after the stubs) |
| `shell.mjs` | 13/13 (12/13 once before the wait fix) |
| `screens-mock.mjs` | 36/36 (35/36 once, at midnight: the simulator-drawer check timed out waiting for the search pill; passed on two reruns) |
| `flow-mock` / `sim-panel` / `flow-sim` | 1/1, 4/4, 2/2 |
| `flow-backend.mjs` (real backend, canned) | 3/3, including the learning check |
| `nav-sim.mjs`, all six scenarios, one at a time (real backend + simulator) | 6/6: whole day in ask, plan and quick mode, remove a stop, swap two stops, closure. Plan mode reached 4/5 stops in its first run before the test's 240 s wall-clock limit (it dwells the full planned stays at 300x); 5/5 on the rerun |
| `pwa.mjs` (production build served by the backend) | 8/8: service worker, installable, nothing from /api cached, offline reload, push notification |
| Hard-coded colours | none added (the only hits are the Hallmark stamp comment in `app.css` and the existing brand mark constants in `Brand.tsx`) |

Screens at 390 px, light and dark (T10): `docs/webapp/phase_i_screens/` (plan, Discover, stop sheet with place insights). No horizontal overflow and no page errors in either theme.

## 7. Section 6 of the spec: nothing regressed (T13)

| Feature | Check |
|---|---|
| Design tokens and components | screens-mock 36/36; screenshots light/dark |
| Weather chip and per-stop weather | shell weather checks; places-v3 now stubs and renders it |
| Source badges and Refresh details | stop sheet screenshot (Example badges, Refresh details); places tests |
| Places budget ledger and field policy | `test_places_budget`, `test_team_merge` (all Google calls in the ledger) |
| Changes-applied panel, route overview, Reroute | screens-mock; nav-sim |
| Simulator (vehicle, speeds, located events) | sim-panel 4/4, flow-sim 2/2, nav-sim quick and closure |
| Alert bar and alert actions | screens-mock alert checks; nav-sim closure (accept the change, the drive goes on) |
| Clock rule | `test_clock_rule` in pytest |
| Consent rule | monitor tests (proposals only, nothing applied without accept) |
| Self-learning, "Popular with travellers" | `test_learning_loop`, flow-backend learning check |

## 8. Not verified

- Live Google Places calls (no key in tests), live Gemini, real Open-Meteo, n8n itself, and the Postgres/Supabase stores (`orbis_place_*`, ledger, fetched POIs): code paths are tested with fakes only. `apply_orbis_schema.py` was not run against Supabase.
- Real-GPS Live navigation on a phone.
- `prod-check.mjs`.

## 9. Questions for the teammates

**Meenakshi**
1. Your local `munnar_pois.json` had 175 places; the committed one has 190. I re-keyed `signals_snapshot.json` by exact name. Please confirm, and regenerate the snapshot from the committed file when you can: 16 places have no signals, and Punnayar Waterfalls was dropped.
2. In July the Gem top 10 is made only of places without signals, because missing S (demand) is re-weighted away while known July demand is low. Keep that, or treat missing S like missing D (the region's monthly median)?
3. Place search no longer asks Google for rating (Text Search Pro instead of Enterprise). The search cards show rating only for places we already have. OK?
4. In Postgres mode `fetched_pois` does not store opening hours, so an imported place plans with default hours, but `defaulted` does not list `opening_hours`. Should the import mark it, or should hours go into the place-facts store with the 30-day expiry?
5. Did you create `place_signals` / `place_season` in the shared Supabase? They are `orbis_place_signals` / `orbis_place_season` now; the old ones would be unused.

**Lakshmi**
6. The weather workflow needs `WEATHER_MODE=mock`, which also mocks the app's weather chip. Should n8n post to a separate demo server, or should the agent accept n8n rain in live weather mode too?
7. The weather workflow is not exported in `monitor/n8n/`. Can you add the JSON (without secrets)?
