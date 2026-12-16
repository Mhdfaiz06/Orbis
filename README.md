# Orbis — Dynamic Smart Tourism Planner

Final-year BTech CSE capstone (Saintgits College of Engineering). A Kerala-focused travel planner that builds a
personalised, feasible multi-day itinerary from **verified place data** and **re-plans it** when conditions change
(rain, closures, delays).

**The LLM never invents places or numbers.** Places come from OpenStreetMap and Wikidata, the LLM only ranks the
given list (its answer is validated against the input ids), and a deterministic optimiser (TOPTW, ALNS) builds the
schedule.

Detailed per-module progress: **[PROGRESS.md](PROGRESS.md)**.

---

## Repo layout and how to run

One backend serves everything on one port: the API at `/api`, the traveller app at `/` and the operator console at
`/console/`.

| Folder | What it is |
|---|---|
| `backend/app/` | FastAPI backend: planner, editing and versions, monitor, group trips, `/api/capabilities`, static serving of both front ends |
| `app/` | traveller web app (React, Vite, installable PWA): Plan, Itinerary, Trip, Group, More. Spec: [docs/APP_SPEC.md](docs/APP_SPEC.md) |
| `dashboard/` | operator console (React, Vite), served at `/console/` |
| `shared/` | TypeScript shared by both front ends: API clients, types, mocks for `?mock=1`, the edit logic, design tokens |
| `recommender/`, `fetch_engine/`, `data/` | place ranking (Gemini or canned rules) and place data |
| `tests/` | Python tests (`pytest -q`); the app's browser tests are in `app/tests/`, the console's in `dashboard/scripts/` |
| `scripts/` | `start-demo`, `start-real`, `build-all` (PowerShell and bash) |
| `docs/` | `RUNNING.md`, `PHONE_TESTING.md`, `APP_SPEC.md`, `API_V2.md`, `screens/` |

```powershell
pip install -r requirements.txt                                   # Python deps (a .venv is recommended)
powershell -ExecutionPolicy Bypass -File scripts\build-all.ps1     # build app/ and dashboard/ (bash: scripts/build-all.sh)
powershell -ExecutionPolicy Bypass -File scripts\start-demo.ps1    # offline demo: memory store, mock weather, canned ranking
powershell -ExecutionPolicy Bypass -File scripts\start-real.ps1    # real use: Supabase, live weather, Gemini (reads .env)
```

Then open `http://localhost:8000/` (app) and `http://localhost:8000/console/` (console). Without a backend, the app
also runs on its own with demo data: `cd app && npm run dev`, then `http://localhost:5174/?mock=1`.

- Settings, the two modes and how to check which store is in use: [docs/RUNNING.md](docs/RUNNING.md).
- Phones (HTTPS tunnel, install, permissions): [docs/PHONE_TESTING.md](docs/PHONE_TESTING.md).
- Tests: `pytest -q`; `cd app && npm run test:e2e` (all browser tests for the app); `cd dashboard && npm run test:unit
  && npm run test:e2e`.

---

## Status (2026-10-21)

| Module | State |
|---|---|
| 1. Data fetching (`fetch_engine/`) | **Working live.** Munnar: 190 POIs from OSM + Wikidata (schools and fragments filtered; Supabase `fetched_pois` needs the 4-row delete in PROGRESS) |
| 2. POI selection with LLM (`recommender/`) | **Working live** on the real data: shortlist → Gemini → validator, one retry, `canned` fallback, in-memory cache |
| 3. Monitoring (agentic monitor + observability) | Trace spans + `/api/traces` + `WS /ws/traces` done; n8n/LangGraph monitor and dashboard **not started** |
| 4. Scheduling (`backend/app/scheduling/`) | Done: cluster-first days → Phase-1 insertion → ALNS → local search; OSRM road times, lunch break, replanning |
| 5. Interface (backend API, web, mobile) | Backend API done; day-planner web page in `dashboard/`; pipeline dashboard and Flutter app **not started** |

Tests: **317 passed** (`pytest -q`, offline, ~8 s).

---

## Navigation in the app: limits

The app is a web app (PWA). Navigation works while Orbis is open and in front: it keeps the screen on (Wake Lock), but
a browser cannot keep following you with the screen locked or the app in the background. That needs a native app
(React Native + Expo, planned). There is no Google live traffic: arrival times use OSRM road times with Orbis's
learned or simulated traffic (or TomTom when `TOMTOM_API_KEY` is set). Spoken directions use the device's own speech
engine, so their quality varies. The same three points are shown in the app under More > Navigation.

## Setup

Python 3.11+ (developed on 3.11.9, Windows).

```bash
python -m venv .venv
source .venv/bin/activate            # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                 # PowerShell: Copy-Item .env.example .env
```

Fill `.env` (never commit it):

| Variable | Needed for | Notes |
|---|---|---|
| `GEMINI_API_KEY` | `--llm` categorisation, `RECOMMENDER_MODE=live` | Google AI Studio key |
| `DATABASE_URL` | `--db`, `--apply-schema` | Supabase **Session pooler** URL (see below) |
| `GOOGLE_PLACES_API_KEY` | `--google` only | optional |
| `RECOMMENDER_MODE` | backend | `canned` (offline, rule-based) or `live` (Gemini) |
| `WEATHER_MODE`, `MOCK_WEATHER` | backend | `mock` + `clear/rainy/...`, or `live` (Open-Meteo) |
| `OVERPASS_URLS` | fetch | optional; comma-separated mirrors, tried in order |
| `RECOMMENDER_FALLBACK` | backend | `canned` = use the offline ranking if Gemini fails twice (labelled `canned_fallback`); `none` = HTTP 502 |
| `RECOMMENDER_TIMEOUT_S` | backend | seconds per Gemini reply (default 45); slower falls back to canned when `RECOMMENDER_FALLBACK=canned` |
| `RECOMMENDER_CACHE` | backend | `1` = reuse Gemini replies for identical requests (in memory, still validated) |
| `ROUTING_MODE` | backend | `osrm` (road times, cached in `.route_cache/`) or `haversine` (straight line ×1.4, offline) |
| `START_LAT`, `START_LON` | backend | day start point (default Munnar town centre) |
| `CORS_ORIGINS` | backend | origins allowed to call the API (default `http://localhost:5173,http://127.0.0.1:5173`) |
| `ROUTE_SIMPLIFY_M` | backend | Douglas-Peucker tolerance for day geometry in metres (default 10; 0 = full OSRM shape) |
| `VITE_API_URL` | dashboard | API base URL for the page (default `http://localhost:8000`) |
| `LUNCH_START`, `LUNCH_MINUTES` | backend | daily lunch break (default 13:00, 60 min; `0` = off; request `include_lunch`) |

OpenStreetMap (Overpass), Wikidata and Open-Meteo need **no API key**.

**Supabase URL format.** The direct host `db.<ref>.supabase.co` is IPv6-only and does not resolve on IPv4-only
networks. Use the Session pooler (port 5432; the 6543 transaction pooler breaks psycopg prepared statements):
```
DATABASE_URL=postgresql://postgres.<ref>:<password>@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require
```
No `[brackets]` around the password; URL-encode special characters (`@` → `%40`, `%` → `%25`).

---

## Testing

All tests are offline: no network, no database, no LLM calls (a fake LLM client is installed by `tests/conftest.py`).

```bash
pytest -q                                   # everything (317)
pytest -q tests/test_fetch_engine.py        # data fetching: parsing, dedup tiers, filters, categories (23)
pytest -q tests/recommender                 # LLM recommender: shortlist, selection, cache, validator (101)
pytest -q tests/backend                     # API, adapter, routing, replan, traces, weather (76)
pytest -q tests --ignore=tests/recommender --ignore=tests/backend --ignore=tests/test_fetch_engine.py   # scheduler (110)
python -m unittest tests.test_fetch_engine -v   # fetch engine without pytest
```

### Manual checks against live services (not part of the test suite)
```bash
# 1. Fetch Munnar to JSON only (no DB write); look at the category counts and the "Dropped ..." log lines
python -m fetch_engine.pipeline --region munnar --llm --out data/munnar_pois.json -v

# 2. Same thing offline from the cache (.fetch_cache/, 7-day TTL)
python -m fetch_engine.pipeline --region munnar --offline --llm

# 3. Create/upgrade the DB table, then save (writes to Supabase)
python -m fetch_engine.pipeline --apply-schema
python -m fetch_engine.pipeline --region munnar --llm --db --out data/munnar_pois.json

# 4. Backend end-to-end on the fetched data: plan -> simulate rain -> replan -> traces
bash scripts/demo_backend.sh
```

---

## Day planner demo (from a clean terminal)

```bash
# once: Python + Node deps, data, road-time cache
python -m venv .venv && .venv/Scripts/activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m fetch_engine.pipeline --region munnar --offline --llm --out data/munnar_pois.json   # from .fetch_cache
python -m backend.app.services.routing --warm munnar     # ~16 OSRM calls; writes .route_cache/
(cd dashboard && npm install)

# terminal 1: backend in demo settings (real Gemini, canned fallback, reply cache, road routing)
RECOMMENDER_MODE=live RECOMMENDER_FALLBACK=canned RECOMMENDER_CACHE=1 ROUTING_MODE=osrm WEATHER_MODE=mock   uvicorn backend.app.main:app --port 8000

# terminal 2: the page on http://localhost:5173 (API from VITE_API_URL, default http://localhost:8000)
cd dashboard && npm run dev
```
PowerShell: set the variables with `$env:RECOMMENDER_MODE="live"` etc. before `uvicorn`.

**Pre-run before presenting:** restart the backend, then plan each demo profile once from the page (nature + tea,
heritage + religious + museum, adventure + viewpoint; the day counts you will show). The Gemini reply (in memory,
`RECOMMENDER_CACHE=1`) and the route geometry (`.route_cache/`) are then cached, so the live plans come back in ~1–2 s.
A first live plan takes 5–30 s (one Gemini call); a reply slower than 45 s (`RECOMMENDER_TIMEOUT_S`) falls back to the
canned ranking, labelled "Canned fallback" on the page.

Without the backend: open http://localhost:5173/?mock=1 (or click "Show example plan" when the page cannot reach the
planner) to show the saved real plan `docs/examples/plan_response_munnar_3day.json`.
Screenshots: `cd dashboard && npx playwright install chromium && npm run screenshots` (writes `dashboard/screenshots/`).

## Running

**Demo settings** (in `.env`): `RECOMMENDER_MODE=live`, `RECOMMENDER_FALLBACK=canned`, `RECOMMENDER_CACHE=1`,
`ROUTING_MODE=osrm`. Warm the road-time cache once while online, so the demo works without OSRM:
```bash
python -m backend.app.services.routing --warm munnar     # ~16 OSRM calls, rate-limited; writes .route_cache/
```

```bash
# Backend API (Swagger UI at http://localhost:8000/docs)
RECOMMENDER_MODE=canned WEATHER_MODE=mock uvicorn backend.app.main:app --reload --port 8000

# Standalone recommender service (live mode needs GEMINI_API_KEY)
uvicorn recommender.main:app --port 8001
```
The backend reads `data/<region>_pois.json` (or `POI_DATA_FILE`) and merges curated facts from
`data/overrides/<region>.json`. Endpoint shapes: `docs/API_CONTRACTS.md` (local doc).

### Fetch engine options
```
--region munnar|thekkady|alleppey|kochi|varkala|wayanad   --bbox s,w,n,e
--llm          Gemini fallback categorisation for places the rules cannot place
--db           upsert into Postgres table fetched_pois      --apply-schema   create/upgrade table, exit
--offline      cache only        --refresh   ignore cache   --google   Google Places backfill
--osm-json F / --wikidata-json F    use a manual export     --print-query osm|wikidata
--out F (recommender JSON)       --full-out F (full JSON with keys, sources, subcategory)   -v
```

### If Overpass is slow or down
`overpass-api.de` round-robins between two backends (`lz4`, `z`); when one is full the shared name keeps
failing. The default mirror list therefore names `lz4.` and `z.` directly, then private.coffee and kumi. Each of
the 7 query groups is cached once it succeeds, so just re-run to retry the rest.
```bash
python -m fetch_engine.pipeline --region munnar --print-query osm      # paste into https://overpass-turbo.eu
python -m fetch_engine.pipeline --region munnar --osm-json export.json --out data/munnar_pois.json
```

---

## Group Preference Merge (`recommender/group_merge.py`, Phase II M1)

When planning a trip for multiple people, `merge_preferences(base, members)` combines each member's `MemberPreferences` with the shared `base` trip settings into a `MergedPreferences` result (`preferences`, `conflicts`, `weights`, and `neutral_members`):

1. **Interests and preferred categories (frequency + tie-breaking):** Blank entries are ignored and duplicates inside a single person's list are counted only once. Items are then ranked by how many group members picked them (most popular first). If two items tie on frequency, the one that was seen first stays first.
2. **Must-visit places and single-member conflicts:** All `must_visit` requests from members are combined into a single deduplicated list in first-seen order. In a multi-member group, if only one member requests a place, the place is still kept in the merged list and a conflict message is added to `conflicts` noting who requested it.
3. **Group budget and budget conflicts:** If `base` includes an explicit `"budget"` (any non-`None` number, including `0`), that base budget takes priority. Otherwise, the lowest positive (`> 0`) member budget is multiplied by the group size (or `0.0` if no member gave a positive budget). Whenever members specify different positive budgets, a budget difference is reported in `conflicts`.
4. **Accessibility:** `accessibility_required` becomes `True` if either `base` or at least one group member requires accessibility; otherwise it is `False`.
5. **Neutral members:** A member who has neither `interests` nor `preferred_categories` (after trimming blanks) is identified as neutral (`is_neutral_member(...)` returns `True`, and their `member_id` is recorded in `neutral_members`). They still count in `group_size` without creating preference conflicts.
6. **Preference weights:** Each interest and preferred category gets a weight equal to the fraction of group members who prefer it (`count / group_size`, rounded to 4 decimal places), stored in `weights["interests"]` and `weights["preferred_categories"]`. For example, if 2 out of 2 members share an interest, its weight is `1.0`.

---

## Gem Score & LLM Re-ranking (`recommender/gem.py`, Phase II/III M2)

Candidates in `recommender/shortlist.py` and `recommender/canned.py` are scored using the composite **Gem Score**:

```
G = w_r * R + w_p * P + w_s * S + w_f * F - w_d * D
```

- **Components (`0.0` to `1.0`):**
  - `R` (**Bayesian rating**, `bayes_rating`): `adjusted = (count / (count + 50)) * rating + (50 / (count + 50)) * category_mean`, normalized by `5.0` (`PRIOR_COUNT = 50`). It calls `planning_facts.smoothed_rating`, the one Bayesian average in Orbis (the scheduler's `rating_bonus` uses it too). Returns `None` when rating or review count is missing/zero so low-sample 4.8 ratings cannot beat 4.5 with thousands of reviews.
  - `P` (**Popularity**, `popularity`): Returns `None` when both Google review count (`count`) and learned popularity (`place_stats`) are missing. When Google review count is missing (`None`) and learned popularity is available, uses learned popularity directly instead of blending against a `0.0` prior. When Google review count is available, uses the logarithmic prior `min(1.0, log10(count + 1) / 5)` (or `0.0` when `count == 0`); when both sources are available, blends them via `(1 - w) * prior + w * learned` using `w = n_trips / (n_trips + 20)`.
  - `S` (**Season demand**): Monthly `demand_index` (`0..1`) read offline from `SignalStore` (`data/signals_snapshot.json`).
  - `F` (**User fit**, `calculate_fit_score` in `recommender/scoring.py`): Existing interest, category, budget (`calculate_budget_score`), accessibility, and weather suitability matching normalized to `0..1`.
  - `D` (**Climate hazard**): Monthly hazard severity (`0..1`) from `SignalStore` / `climate_hazard.py`. A place with no hazard of its own is ranked with the region's median hazard for that month (`month_baseline_hazard`), never 0; that value never triggers the hard block, and the place's facts still say unknown. Shown in the app as "typical for the month", never as a forecast.
- **Each signal counts once per stage:** the shortlist uses the Gem Score (rating as `R`, learned visits inside `P`); the schedule uses the rating bonus and the learned bonus (`learning/affinity.py`, at most +-2 on the 0-10 preference score). Neither is added twice in the same stage.
- **Configurable weights (`data/gem_weights.json`):** Defaults are `r=0.30, p=0.20, s=0.15, f=0.35, d=0.30` with `hard_hazard_limit=0.85`. Edit `data/gem_weights.json` (or point `GEM_WEIGHTS_FILE` to another JSON file) to tune weights without modifying Python code.
- **Missing-data handling:** Missing metrics stay `None` (never guessed as `0`). Positive weights across available `R, P, S, F` components are re-normalized automatically before subtracting `w_d * D`.
- **Hazard hard-blocking:** Non-mandatory POIs with `hazard >= hard_hazard_limit` (`0.85`) are excluded before ranking rather than merely penalized; mandatory `must_visit` POIs are preserved. The plan notes name them ("Skipped because of the heavy rain season in July ...").
- **LLM facts & validator (`recommender/prompt.py`, `recommender/validator.py`):** Every shortlisted candidate passed to Gemini includes `{id, name, category, rating, rating_count, season_note, hazard, trend, learned_visits}` (`null` when unavailable). `validate_recommendations` still rejects unknown/invented POI IDs, and strips mismatched numerical claims (ratings, review counts, visit counts, entry fees) from explanations via `sanitize_explanation_claims` without dropping valid POIs.
- **Offline fallback:** When `GEMINI_API_KEY`, ratings, or `place_stats` are unavailable, `RECOMMENDER_MODE=canned` / `RECOMMENDER_FALLBACK=canned` ranks using available Gem Score components with grounded template explanations and zero network calls.
- **Commands:**
  ```powershell
  .\.venv\Scripts\python.exe -m pytest tests/recommender/test_gem_m2.py -v
  .\.venv\Scripts\python.exe scripts/evaluate_m2_gem.py
  ```

## Discover, Places V3 & MCP Additions (Phase II/III M3 & M4)

- **`GET /api/discover` (`backend/app/api/discover.py`, `backend/app/services/discover.py`):** Offline ranked discovery feed (up to 12 cards) combining trending `place_stats`, Gem-scored snapshot places, and similar/`co_visits` matches with hazard/closure exclusions, deterministic MMR diversity, and every 5th card as an exploration slot.
- **`GET /api/places/search` (`backend/app/api/places_v3.py`, `backend/app/services/places_v3.py`):** Queries Google Places Text Search (up to 8 results) when `GOOGLE_PLACES_API_KEY` is configured, or falls back offline to `pg_trgm` / local trigram search on `fetched_pois` (`source: "local"`). Exposed under `place_search` in `/api/capabilities`.
- **`POST /api/places/import`:** Imports a `google_place_id` into `fetched_pois` with `confidence: "provisional"`, runs `fetch_engine.dedup` (merging existing OSM/Wikidata places rather than duplicating rows), `llm_categorize`, and `climate_hazard`, defaults missing `opening_hours` / `visit_duration_minutes` / `entry_cost` from `data/conditions/defaults.json`, lists defaulted keys in `defaulted`, is idempotent by `google_place_id`, and returns `503 unavailable` without a key.
- **`GET /api/places/{poi_key}/insights`:** Returns available ratings, cached monthly `season` / `hazard`, `learned_visits`, `trend`, and `peak_hours`, omitting missing fields cleanly (never substituting `0`).
- **MCP tools (`mcp_server/server.py`):** Added `discover_places` and `import_place` (explicit confirmation prompt in tool description), communicating strictly over HTTP via `_call`.
- **`GET /api/results` (`evaluation/results.json`):** Includes a flat `learning` section recording real offline Munnar Gem Score evaluation metrics.

---

## Changes log

### 2026-10-21 (later) — road routing, start point, demo settings
- Road travel times from OSRM (`backend/app/services/routing.py`): one `/table` matrix per plan (recommended + rain
  reserve + start point), reused by replans; `/route` per day for the map geometry; disk cache `.route_cache/`;
  10 s timeout, one retry, then an explicit Haversine ×1.4 fallback (`itinerary.routing.source`, warning, trace).
- Each day starts at a start point (default Munnar town centre), so the first stop has a real travel leg.
- Response: per day `route {geometry, legs, source}`, per visit `stay_minutes`; `cache_hit`, `itinerary.routing`,
  `itinerary.start`.
- Shortlist → Gemini → validator → diversity cap; one retry, `RECOMMENDER_FALLBACK`, in-memory `RECOMMENDER_CACHE`.
- Data: schools/colleges and "Part of ..." fragments dropped (190 Munnar POIs); `wikidata_id` exported for the
  backend; 15 more curated visit durations.

### 2026-10-21 — live data, cleanup, worship sub-types
- **Supabase**: fetch engine writes its own table `fetched_pois` (RLS on, no policies) instead of the existing
  hand-designed `pois` table (district/climate model, left untouched). New column `subcategory`.
- **Overpass root cause**: shared `overpass-api.de` name hit an overloaded backend; mirrors now list `lz4`/`z`
  directly; 15 s connect timeout (was 120 s for connect+read); queries declare `[maxsize:64MiB]`.
- **Cleanup**: name filter drops parking/resort/stay/hotel/lodge/homestay/spa/shop/store and placeholder names (each
  logged); Gemini may answer `skip` for non-tourist places; a worship word in the name beats a weak OSM tag.
- **Dedup Tier 3**: same normalised name within 2 km when one side has a Wikidata id; national parks by name alone.
- **Categories**: Wikidata labels with spaces ("national park") now match underscore rules; all named places of
  worship are fetched; `worship_site` carries `subcategory` = church | temple | mosque, used by the backend.
- Munnar live run: 224 raw → 204 merged → 194 kept; saved to Supabase.

### 2026-10-20 — backend pipeline
- Recommender package (`recommender/`, canned + live modes, validator on both), backend API (plan, replan, simulate
  rain, POIs, weather, traces), adapter recommender → scheduler, observability spans, offline demo script.
- Scheduler fixes: replan used the trip start date for day N; destroy config + locked visits on replan.

### Earlier
- Fetch engine (PR #3), Overpass resilience (PR #4), scheduler (TOPTW: Phase 1, ALNS, local search).

---

### Group split-and-meet (`backend/app/scheduling/group_split.py`)

`plan_split_and_meet` splits a single day across independent `Subgroup` tracks and reconverges everyone at a common stop.

- **Inputs**: `day_start`, `day_end`, `subgroups` (`Subgroup(id, members, wanted_poi_ids)` in priority order), `meet_candidates`, `meet_minutes`, `pois` (`poi_id -> POI` with duration, opening windows, operating days, and closed dates), a `travel_minutes(a, b)` lookup, and optional `must_end_together` / `origin_id`.
- **Outputs**: `SplitPlan` containing `feasible`, `meet_poi_id`, `meet_start`, `meet_end`, `by_subgroup` (ordered `SplitVisit` stops), `waiting_minutes` per subgroup, and `violations` (reporting unknown or unfittable places rather than silently dropping them).
- **Limits & fallback**: capped at **6 wanted places per subgroup** (`MAX_WANTED = 6`; extra items are flagged in `violations`), **1 meeting place per call** (chosen to minimise dropped stops, total wait time, and meeting start), and a **straight-line fallback** (Haversine × 1.4) when road times are missing.

---

## Repository layout
```
fetch_engine/   sources/ (osm, wikidata, google) · dedup · filters · enrichment/ · export · db · schema.sql · pipeline (CLI)
recommender/    service (mode switch) · canned · recommendation (Gemini) · prompt · scoring · validator · main (FastAPI)
backend/app/    main · config · observability · api/routes · schemas · services/ · scheduling/
data/overrides/ curated per-region facts (estimates, marked with "source")
scripts/        demo_backend.sh · show_itinerary.py
tests/          scheduler · test_fetch_engine · recommender/ · backend/ · fixtures/
```
