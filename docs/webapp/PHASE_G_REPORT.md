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
