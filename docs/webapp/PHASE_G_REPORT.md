# Phase G report: Google Places on a free budget (branch places-budget-v1)

Spec: `docs/webapp/11_GOOGLE_PLACES_BUDGET_PROMPT.md` (found at the repo root; moved there). Branched from `sim-fixes-v1` (d0ff164, stacked on PR #19).

## Step 0. Verified before coding (read 2026-12-11)

### Pricing tiers and free quotas (Places API (New), web service)

Sources: [SKU details: Places (New)](https://developers.google.com/maps/billing-and-pricing/sku-details/places),
[Place data fields (New)](https://developers.google.com/maps/documentation/places/web-service/data-fields),
[Core services pricing list](https://developers.google.com/maps/billing-and-pricing/pricing),
[India pricing list](https://developers.google.com/maps/billing-and-pricing/pricing-india).
No "last updated" date is shown on these pages.

A request is billed at **the highest SKU of any field in its field mask** ("Billed at the highest SKU rate among the
requested fields").

| SKU | Place Details fields that trigger it (the ones we use) | Free / month (global) | Then per 1,000 | Free / month (India list) |
|---|---|---|---|---|
| Essentials (IDs Only) | `id`, `name`, `attributions`, `photos` | unlimited | - | unlimited |
| Essentials | `location`, `formattedAddress`, `types` | 10,000 | $5.00 | 70,000 |
| Pro | `displayName`, `primaryType`, `businessStatus`, `googleMapsUri` | 5,000 | $17.00 | 35,000 |
| Enterprise | `regularOpeningHours`, `currentOpeningHours`, `nationalPhoneNumber`, `internationalPhoneNumber`, `websiteUri`, `rating`, `userRatingCount`, `priceLevel` | 1,000 | $20.00 | 7,000 |
| Enterprise + Atmosphere | `reservable`, `reviews`, `editorialSummary` (and the other atmosphere fields) | 1,000 | $25.00 | 7,000 |

Text Search (New): only `places.id`, `places.name`, `places.attributions` (and `consumerAlert`, `movedPlace`,
`movedPlaceId`, `nextPageToken`) keep it at **Text Search Essentials (IDs Only), unlimited free**. `places.displayName`
and `places.location` are **Text Search Pro** (5,000 free, $32.00 per 1,000).

Which list applies depends on the billing account's country; we do not know Faiz's, so the caps below are set under
the **global** quotas (the stricter ones). The India list is roughly 7x more generous.

### Caching and attribution terms

Source: [Policies and attributions for Places API](https://developers.google.com/maps/documentation/places/web-service/policies).
The [Service Specific Terms](https://cloud.google.com/maps-platform/terms/maps-service-terms) page could not be read by
the fetcher (truncated); the rules below are as the Policies page states them, citing those terms.

- Place IDs are "exempt from the caching restrictions"; "You can therefore store place ID values indefinitely."
- Latitude/longitude may be cached "for up to 30 consecutive calendar days", then deleted.
- For other content (hours, rating, phone, ...) the Policies page gives no longer allowance; it advises storing the
  place ID "to fetch fresh details". **We treat 30 days as the hard maximum for every Google field** (config
  `PLACES_GOOGLE_MAX_DAYS`, clamped to 30), and keep only the place ID permanently.
- Attribution when the content is not on a Google map: "the Google Maps logo whenever possible", or where space is
  limited "the text Google Maps"; do not change its capitalisation, wrap or translate it (`translate="no"`); "Position
  attribution near the top or bottom of the content, and within the same visual container". Third-party attributions
  that Google returns must be shown too.
- Reviews and photos carry extra duties (author credit, link, ordering notice). We request neither.

Not verified: the exact wording of the Service Specific Terms (page not readable here), and whether Faiz's billing
account is on the global or the India price list.

### Step 0.1 Fields requested before this change

`backend/app/places/sources.py` (commit d0ff164):

- Text Search mask `places.id,places.displayName,places.location` -> **Text Search Pro**.
- Place Details mask: `id, displayName, formattedAddress, location, types, primaryType, nationalPhoneNumber,
  internationalPhoneNumber, websiteUri, regularOpeningHours, currentOpeningHours, priceLevel, rating, userRatingCount,
  reservable, businessStatus, googleMapsUri` -> `reservable` is an Atmosphere field, so **every details call was billed
  as Enterprise + Atmosphere** (the most expensive Place Details SKU, 1,000 free a month).
- The cap was `PLACES_DAILY_CAP` = 200 a day, counted once per place run (not per HTTP call): up to about 6,000 runs
  (12,000 HTTP calls) a month, far over the 1,000 free Atmosphere requests.

### Step 0.2 Calls per action before this change

| Action | Google calls | Notes |
|---|---|---|
| Open one stop sheet, not cached, no stored place id | 2: Text Search (Pro) + Place Details (Enterprise + Atmosphere) | counted as 1 against the daily cap; Wikidata 1 (free) |
| Open the same sheet again within 7 days | 0 | whole record cached 7 days (the shortest TTL) |
| Plan a 3-day trip | 0 | the planner never calls the place service |
| Fetch engine, default (`python -m fetch_engine.pipeline --region munnar`) | 0 | Google only with `--google` |
| Fetch engine with `--google` | 1 Nearby Search (Pro: `places.id,displayName,location,types`), no details calls | cached by the fetch cache |

Measured live on 2026-12-11 before the change: one sheet open of KDHP Tea Museum made 2 HTTP calls
(`places:searchText` 200, `places/{id}` 200) and the counter showed 1 of 200.

### Step 0.3 What planning reads today

- Scheduler (`services/pipeline.py: to_scheduler_poi`): `opening_windows`, `closed_weekdays`, `closed_dates`,
  `seasonal_closures`, `visit_duration_minutes`, `entry_cost`, `indoor`/`outdoor`, `category` -> all from
  `data/<region>_pois.json` plus `data/overrides/<region>.json`. Default window when none: the scheduler default.
- Recommender (canned and Gemini): category, description, entry cost, indoor/outdoor, must-visit/avoid; **no rating,
  no business status, no Google hours**.
- Place details (`/api/places/{id}`) were display-only: nothing from Google reached the plan.

## Phase 1: field policy, ledger, monthly caps, budget route (G3, G4, G5)

- `backend/app/places/fields.py`: groups G1 status (Pro), G2 hours (Enterprise), G3 quality (Enterprise), G4 contact
  (Enterprise); `build_mask(groups)` returns the mask and the tier it bills at; reviews, photos and every atmosphere
  field are forbidden (a mask containing one raises). The Text Search mask is `places.id` only (IDs Only, free); the
  search now uses a ~300 m `locationRestriction` rectangle, and the location used to check the match comes from the
  details call.
- Effect on one stop sheet: Text Search Pro + Place Details **Enterprise + Atmosphere** before; Text Search **IDs
  Only (free)** + Place Details **Enterprise** after (`reservable` dropped).
- `backend/app/places/budget.py`: monthly caps per budget class (high = Enterprise, mid = Pro, low = Essentials;
  defaults 700 / 3,500 / 8,000 under the global free quotas 1,000 / 5,000 / 10,000), a daily soft cap of
  monthly / 30 x 2, month and day in Kerala time, a "tight" rule (past 80 % of the high tier only plan-commit and
  day-of-travel triggers may call), and a call log (ts, place id, groups, tier, trigger, status, ms; no secrets).
- Ledger persistence: Postgres tables `orbis_places_usage` and `orbis_places_calls` (schema_orbis.sql) when the
  itinerary store is Postgres, else a SQLite file at `PLACES_LEDGER_PATH` (default `.state/places_ledger.sqlite3`,
  git-ignored, created on first use). The in-memory daily counter is no longer used for Google (it still caps traffic).
- `GET /api/places/budget` (per tier used / cap / free quota / today / day cap, month, days left, paused, reason), a
  `google_places` entry in `/api/providers`, and `/api/places/usage` keeps its old keys (now the month's high tier).
- Tests can no longer reach Google or Wikidata whatever `.env` holds: the root `tests/conftest.py` blanks
  `GOOGLE_PLACES_API_KEY`, sets `PLACES_WIKIDATA=off` and puts the ledger in the test's temp folder.

## Phase 2: triggers, single flight, cache with provenance, unify_place (G1, G2, G12, G13)

- `backend/app/places/policy.py`: the five triggers and their groups (plan commit G1-G3, day of travel G1 + today's
  hours, sheet open G1-G4, refresh G1-G4 at most once per place per hour, user add G1-G2); group TTLs (status 7 days
  or 1 for today's stops, hours 7, rating/price 30, contact 30), each clamped to `PLACES_GOOGLE_MAX_DAYS` (at most 30);
  a group past its TTL is **stale** (shown, marked "may be out of date", ranked below OpenStreetMap and Wikidata);
  past the maximum it is **deleted** (`purge`, also run once a day from the monitor loop); the place id is kept.
- `PlaceDetailsService` now keeps per-place Google state (place id, fields per group with fetch time, no-match until,
  retry after a refusal). Each run asks only for the groups that are missing or expired for its trigger; the IDs-only
  search runs only when no place id is known; "no Google result" is remembered 30 days; after a budget refusal the
  place is not retried for an hour. Concurrent requests for a place share one run (single flight). The raw audit
  table keeps only which Google fields came back, not their content; review text is never requested or stored.
- `backend/app/places/facts.py: unify_place` gives every fact its source (google | osm | wikidata | data_file),
  fetched_at, expires_at and stale flag; precedence Google (fresh) > OSM > Wikidata > Google (stale) > our data file
  (our data file is the last resort for hours). Location: ours, unless missing; Google more than 150 m away is flagged
  `location_mismatch`, never averaged in.
- Plan commit: `POST /api/plan` starts background lookups for the plan's stops only. Day of travel: `POST
  /api/monitor/watch` (Start) starts them for today's stops with today's hours. `GET /api/places/{id}/facts`
  (`?fetch=missing` asks within policy); `POST /api/places/{id}/refresh` is now the traveller's button (no token;
  rate limited; returns `refused`: rate_limited, budget_paused, daily_cap, budget_tight, no_key, no_match).
- Fetch engine: unchanged; it makes no Place Details calls and uses Google only with `--google` (one Nearby Search,
  Pro). Not re-run; `data/*_pois.json` untouched.

## Phase 3: planning facts, snapshot, closures (G8-G11)

- `backend/app/places/planning_facts.py`, applied in `PlannerService.plan` through `place_facts` (set to
  `PlaceDetailsService.planning` in main.py). It reads only stored facts, never calls Google.
  - Hours -> `opening_windows` + `closed_weekdays`; a conflict with our data file uses the stricter window and is
    logged; hours that are not fresh Google hours close `PLACES_HOURS_MARGIN_MIN` (30) minutes early and are tagged
    "unverified". Places never looked up keep their data-file hours unchanged (default picked, so plans for places
    without facts are the same as before).
  - `CLOSED_PERMANENTLY` and `CLOSED_TEMPORARILY` are left out of new plans (Google gives no reopening date). A place
    that turns permanently closed gets a monitor closure (`source: google_places`), so existing plans get the usual
    consent-gated removal proposal.
  - Rating: Bayesian smoothing `(v*R + m*C)/(v+m)`, C = mean rating of the places with facts, m = `PLACES_RATING_M`
    (50); bonus = `PLACES_RATING_WEIGHT` (0.5) x (smoothed - C) added to the 0-10 preference score; no rating = no
    bonus.
  - Price level: not used (cut per the spec's cut order). Visit duration and crowds: ours (Google has neither).
- Snapshot: the plan stores the facts used per stop (`selection.place_data`, also returned as `place_data` on each
  visit). A replan reuses it; when a refresh changed a stop's hours or status since, the replan's warnings say so
  ("X: opening hours are now 10:00-16:00 (google)"). There is no separate "What changed" screen in this repo yet; the
  lines appear with the plan's warnings.

## Phase 4: in the app (G6, G7)

- Stop sheet: every fact shows its source and age ("Google · updated 2 days ago", "OpenStreetMap", "Our data"),
  stale Google data adds "may be out of date", hours that are not fresh Google hours show an "unverified" tag, chips
  at the top ("Open 09:00–17:00 (Google, 2 days ago)", "Rated 4.3 by 1.2k people", "Closed permanently: left out of
  new plans"), "Details from Google Maps" (with `translate="no"`) inside the same card whenever a Google value is
  shown, and **Refresh details** with ready / refreshing / rate-limited / paused states and the paused line "Live
  Google details are paused for this month. Showing saved details."
- More > Server: "Google lookups: This month: 312 / 700 (high tier)".
- Mock (`?mock=1`): the second stop's hours are a stale fixture; `?mock=1&places=paused` shows the paused budget.
  The demo's values are labelled "Example", never "Google".

## Incident: real calls from a test run (fixed)

During the first full test run after phase 2 (11:39:02-11:39:36 on 2026-12-11), `evaluation/test_eval.py` planned
trips through an app that had read the real `GOOGLE_PLACES_API_KEY` from `.env`. That test lives outside `tests/`, so
the test fixtures that blank the key did not apply, and the new plan-commit trigger looked up each plan's stops.
The ledger recorded it: **27 Place Details calls (Enterprise), 27 IDs-only searches and 12 IDs-only no-matches**
(free), all with trigger `plan_commit`. The same run also made place-tagging calls to Gemini (one answered 429) and
some Wikidata reads; those are not counted in the ledger. No review text or other content was printed.

Fixes: a repo-root `conftest.py` sets `GOOGLE_PLACES_API_KEY=""`, `PLACES_LLM=off`, `PLACES_WIKIDATA=off` and a
throwaway ledger path before anything imports the backend (`load_dotenv` never overrides a set variable), for every
test directory; the app's e2e backends (`app/tests/helpers.mjs`, `app/tests/pwa.mjs`) get the same variables. After
the fix the evaluation tests and the full suite ran with the real ledger file byte-identical before and after.
These 27 calls are real usage and stay in this month's ledger.

## Real check with Faiz's key (after the tests; limit 5 calls)

Backend on this branch (`scripts/start-real.sh`, memory store, ledger in `.state/places_ledger.sqlite3`), one place,
KDHP Tea Museum (`munnar_063`). Google HTTP calls counted from the backend log; ledger rows below.

| Step | Google HTTP calls | Result |
|---|---|---|
| Open the stop sheet | 2: `places:searchText` (IDs Only, free) + `places/{id}` G1-G4 (Enterprise) | answered within 3 s from our data ("pending"); the lookup finished in the background |
| Open it again | 0 | `cache: hit` |
| Refresh details | 1: `places/{id}` G1-G4 (Enterprise) | `refused: null` |
| Refresh details again | 0 | `refused: rate_limited`, button state rate_limited, again in 60 min |
| `GET /api/places/munnar_063/facts` | 0 | hours, status, Maps link, address (expire 2026-12-18) and rating, count, phone, website (expire 2027-01-10) from Google; entry fee from our data file; attribution "Google Maps" |

**3 calls in total.** Ledger, high tier: 27 before (the incident above), **29 after**, cap 700; mid and low 0.
Ledger rows: `12:08:25 G0 ids_only sheet_open ok 1422 ms`, `12:08:26 G1,G2,G3,G4 enterprise sheet_open ok 1296 ms`,
`12:08:32 G1,G2,G3,G4 enterprise refresh ok 1437 ms`.

Before/after for one sheet open of a new place: 2 calls before (Text Search **Pro** + Place Details **Enterprise +
Atmosphere**), 2 calls after (Text Search **IDs Only, free** + Place Details **Enterprise**); reopening within 7 days:
0 before and after; a 3-day plan: 0 Google calls before (facts never reached the plan), one details call per stop
after (plan commit, G1-G3, background), 0 for unplanned candidates.

## Tests run (all on this branch)

| Suite | Result |
|---|---|
| Backend `pytest` (whole repo, includes `evaluation/`) | **1036 passed**; the real ledger file was byte-identical before and after |
| New: `tests/backend/test_places_budget.py` | 8 passed (masks, tiers, monthly cap, Kerala month roll-over, daily cap, tight budget, ledger survives restart, budget route after restart) |
| New: `tests/backend/test_places_policy.py` | 19 passed (missing groups only, plan commit groups, 20 concurrent -> 1 call, 10 cached sheets -> 0 calls, no-match 30 days, stale shown and ranked low, purge after 30 days, no review text, TTL clamp, no key, refresh rate limit, location mismatch, fetch engine has no details calls, hours/margin/stricter window, closed excluded, rating smoothing, plan calls only for its stops, closed place left out and handed to the monitor, Google hours in the next plan and in the replan's change lines) |
| Shared unit (`dashboard: npm run test:unit`) | 63 passed on the committed tree (2 new place-facts tests) |
| App: screens (mock) | 32 passed on the committed tree (2 new: badges/stale/unverified/Refresh/budget line; paused budget) |
| App: shell 13, mock journey 1, backend journeys 2, simulation flow 2, PWA 8, panel 4 | all passed |

Flaky once (passed on rerun): screens "reroute" (an off-route card came first; seen in phase E too).
The PWA "push message" test that failed once before this phase passed in this run.

## Acceptance G1-G14

| # | Result | Evidence |
|---|---|---|
| G1 one details call per planned stop, none for unplanned | PASS (fake) | test_plan_uses_stored_facts...: calls == distinct stops, all G1-G3 |
| G2 reopening the same stops the same day: zero calls | PASS | fake test (10 sheets) and the real check (reopen: 0) |
| G3 never reviews, photos, atmosphere | PASS | mask builder raises on them; every fake call asserts it; `reservable` removed |
| G4 monthly caps per tier enforced and persisted | PASS | budget tests incl. restart; real ledger survived backend restarts (27 -> 29) |
| G5 budget exhausted or no key: plans and saved/free data with a message | PASS | no-key tests; paused budget screen test; planning reads stored facts only |
| G6 every fact shows source and age; Google attribution | PASS (mock UI) | screens test; real facts carry source/fetched_at/expires_at; attribution "Google Maps" |
| G7 Refresh works, rate limited, explains when disabled | PASS | real check (ok, then rate_limited); screens tests (ready, rate_limited, paused) |
| G8 permanently closed: excluded and proposed for removal | PASS (fake) | closed place left out of the next plan; a `google_places` closure is added for the monitor |
| G9 Google hours drive the window; unverified hours add the margin | PASS (fake) | unit tests; next plan keeps visits inside Google's 10:00-16:00 |
| G10 rating through the smoothed score; no rating neutral | PASS | smoothing tests; documented above |
| G11 plans store the facts snapshot; replans reuse it; changes reported | PASS (fake) | `place_data` on visits; replan warning "opening hours are now 10:00-16:00" |
| G12 TTLs within terms; place ids kept; no review text | PASS | TTL clamp test, purge test, review-text test |
| G13 fetch engine: no details calls; data files not overwritten | PASS | source check test; fetch engine not run; `data/*_pois.json` untouched |
| G14 authorship, no trailers, no secrets; earlier suites pass | PASS | commits by mhdfaiz only, no trailers; suites above |

## Follow-up: one hours call per stop on a trip that starts today

Live use after the real check (12:25-12:27) showed a duplicate: the plan-commit lookup fetched each stop's hours,
and pressing Start seconds later fetched today's hours for the same stops again (4-5 extra Enterprise calls per
plan). Now the plan-commit lookup for the stops of a day that is today asks for today's hours in the same call
(`currentOpeningHours`, same Enterprise tier), so Start finds them fresh and makes no call. Test:
`test_a_plan_for_today_fetches_todays_hours_once_so_start_makes_no_second_call`; backend suite 1037 passed, ledger
unchanged.

## Follow-up: the place store keeps what it learns (survives restarts)

Found in live use: with the memory itinerary store, place details were held in memory, so every backend restart
forgot them and planned stops were looked up again (about 8 of the first 44 paid calls were such repeats).

- Without Postgres the place store is now a local SQLite file (`PLACES_DB_PATH`, default `.state/places.sqlite3`,
  git-ignored; `PLACES_STORE=memory` keeps the old behaviour). With Postgres it is unchanged.
- New table `orbis_place_facts` (SQLite and Postgres): every value learned about a place, per field and source, with
  first/last seen. Each lookup records what it found; when a later run's source fails or is off (Wikidata's 403, no
  key, a paused budget), the missing fields are filled from what was learned before, marked `history: true`, with no
  call. A checked edit from the review queue is recorded as source `review`.
- Google's terms limit this: free-source facts (our data, OpenStreetMap, Wikidata, official sites, reviews) are kept
  for good; Google facts carry `expires_at` = fetched + 30 days and the daily sweep deletes them; only the Google
  place id is kept permanently, so a later refresh costs one details call and no search.
- Tests: details survive a restart (0 calls after it); a failing Wikidata is covered by the history; Google rows
  expire and are deleted while free ones stay; an edit is kept. Backend suite **1040 passed**, the real ledger file
  unchanged, no database written into the repo by tests; app backend journeys 2 passed.

## Defaults picked

- Caps under the **global** free quotas (700 / 3,500 / 8,000); the India price list would allow about 7x more.
- Every Google field is kept at most 30 days (only coordinates have an explicit 30-day rule in what could be read);
  the place id is kept permanently.
- Stale Google data ranks below OpenStreetMap and Wikidata but above our data file.
- The 30-minute margin applies only to places that have a facts record; places never looked up plan as before.
- Temporarily closed places are left out of new plans (Google gives no reopening date).
- "Refresh details" no longer needs the monitor token (it is the traveller's button); it is rate limited per place
  and per client, and budgeted.
- Sheet open asks for all four groups (they share the Enterprise tier, so contact costs nothing extra).
- The demo (`scripts/start-all.sh --demo`) does not blank the key: with a key in `.env` it looks up planned stops
  within the caps. Use a separate `.env` or unset the key for a fully offline demo.

## Cut (spec cut order)

- Price-level budget filter. Not built.

## Not verified / not run

- The Service Specific Terms text itself (the page could not be read); the Policies page was used.
- Which price list (global or India) applies to Faiz's billing account.
- The monitor turning a Google `CLOSED_PERMANENTLY` into a removal proposal end to end with the real monitor loop
  (the closure hand-off is tested; the proposal path is the existing, tested closure path).
- Postgres ledger (`PostgresLedger`) against a real database; the SQLite and in-memory ledgers are tested.
- Live navigation's day-of-travel lookup on a phone (tested only through the route with fakes).
- The dashboard's e2e scripts (they need a backend started by hand).
- The weather chip work from the previous session is still uncommitted in this worktree and is not part of this PR.
