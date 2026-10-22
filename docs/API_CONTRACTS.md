# API_CONTRACTS.md

Source of truth for JSON between modules. Change code and this file together.

## 1. Fetch engine → recommender (`data/<region>_pois.json`)
Array of:
```json
{"poi_id":"munnar_001","name":"Mattupetty Dam","category":"nature","subcategory":null,"description":"...",
 "latitude":10.1056,"longitude":77.1266,"visit_duration_minutes":90,"entry_cost":0,"indoor":false,"outdoor":true}
```
Categories: `historical, nature, religious, museum, adventure, wildlife, shopping, viewpoint, beach, leisure`.
`subcategory`: `church | temple | mosque` for `religious` (null if unknown or another category); from the OSM `religion`
tag, else name/label words. `wikidata_id` (e.g. `"Q1234"` or null): popularity signal for the backend shortlist.
Neither is part of the recommender's input model (the backend strips them before the LLM).
`entry_cost` = 0 and duration/indoor are category defaults (not sourced).

## 2. Recommender (`recommender/` package)
In-process: `recommender.service.recommend(user_preferences, pois, mode=None) -> RecommendResponse` (validator always runs).
`RECOMMENDER_MODE=live` (Gemini, needs `GEMINI_API_KEY`; model `GEMINI_MODEL`, default `gemini-3.5-flash-lite`) or `canned`
(deterministic rules in `recommender/canned.py`, no network). The backend calls it in-process; the FastAPI app is optional.

HTTP app (`uvicorn recommender.main:app --port 8001`): `GET /health` → `{status, service, mode}`;
`POST /recommend` body: `{ "user_preferences": UserPreferences, "pois": [POI, ...] }` (FastAPI two-body form — keys are the parameter names).
`UserPreferences`: destination, start_date, number_of_days, budget, currency, daily_start_time, daily_end_time, travel_mode,
interests[], preferred_categories[], must_visit[] (poi names/ids), group_size, accessibility_required, weather_condition.
Response `RecommendResponse.recommended_places[]`: `poi_id, name, score_breakdown{interest_match 0-3, category_match 0-2, must_visit 0-2, poi_relevance 0-1, budget_match 0-1, weather_suitability 0-1}, recommendation_score, reason, mandatory`.
`POST /recommend-demo` reads `recommender/data/user_preferences.json` + `recommender/data/pois.json`, returns the scheduler-shaped list (`poi_id,name,recommendation_score,reason,mandatory`).
Weather words understood by the recommender's weather score: `clear, cloudy, rainy, hot` (anything else scores 0).

**Backend chain** `recommender.service.select(user_preferences, pois, mode, fallback=, stage_hook=) -> Selection`:
1. `recommend.shortlist` (`recommender/shortlist.py`, deterministic, driven by the request's preferences): drops places
   closed on every trip day or open shorter than the visit, entry cost x `group_size` above the per-day budget, further
   than `SHORTLIST_MAX_DISTANCE_KM` from the trip centre; keeps one place per name; scores interest/category + weather +
   popularity (Wikidata id, real description, override entry) - distance. Takes places matching the user's interests or
   categories, capped per category: `SHORTLIST_REQUESTED_CATEGORY_CAP` for preferred categories (and worship when
   interests ask for religious/heritage), `SHORTLIST_CATEGORY_CAP` otherwise, `SHORTLIST_WORSHIP_CAP` for worship not
   asked for; worship sites alternate church/temple/mosque. Only if fewer than `SHORTLIST_MIN` match, adds at most
   `SHORTLIST_TOPUP_MAX` popular non-matching places. Must-visits always in; plus `SHORTLIST_INDOOR_RESERVE` indoor
   places (museums first) as the rain reserve. Span output counts `matching`, `topup`, `reserve`.
2. `recommend.llm` + `recommend.validate` on the shortlist only (contract fields). The LLM is asked for 2-3x the visits
   that fit (a stop = median shortlisted `visit_duration_minutes` + `RECOMMEND_TRAVEL_MINUTES` (15), min
   `RECOMMEND_MIN_SLOT_MINUTES` (30); `RECOMMEND_SLOT_MINUTES` (75) when no durations are known; `RECOMMEND_MIN_FACTOR`/`RECOMMEND_MAX_FACTOR`, cap `RECOMMEND_MAX`); the
   validated list is cut to the max, keeping must-visits.
   **Diversity cap**: when `preferred_categories` has 2+ entries, each category keeps at most
   `max(ceil(visits_needed x RECOMMEND_CATEGORY_SHARE), visits_needed - places of the other categories)` places
   (best scores first; must-visits stay and count), so the cap never leaves days empty when other categories are thin. Dropped ids
   are in the `adapter` span as `category_capped`.
3. Invalid live reply (bad JSON, unknown id, renamed POI, bad score) -> one retry (`RECOMMENDER_RETRIES`, each attempt
   is a `recommend.llm` span; rejected ones have `meta.rejected=true`). Then `RecommenderUnavailable` (HTTP 502), unless
   `RECOMMENDER_FALLBACK=canned`: the canned ranking is used, the span has `meta.fallback=true` and the response says
   `recommender_mode="canned_fallback"`. An unreachable API is not retried (same fallback rule).

| Env var | Default | Meaning |
|---|---|---|
| `RECOMMENDER_MODE` | `live` | `live` or `canned` |
| `RECOMMENDER_FALLBACK` | `none` | `none` (502) or `canned` |
| `RECOMMENDER_RETRIES` | 1 | retries after an invalid live reply |
| `RECOMMENDER_MAX_TOKENS` | 8000 | Gemini `max_tokens` |
| `RECOMMENDER_TIMEOUT_S` | 45 | seconds per Gemini reply (SDK retries off); a timeout counts as unreachable: no retry, then 502 or the canned fallback |
| `SHORTLIST_MAX` / `SHORTLIST_MIN` | 50 / 40 | shortlist size (reserve comes on top) |
| `SHORTLIST_REQUESTED_CATEGORY_CAP` / `SHORTLIST_CATEGORY_CAP` / `SHORTLIST_WORSHIP_CAP` | 25 / 12 / 3 | per-category caps |
| `SHORTLIST_TOPUP_MAX` | 5 | max non-matching popular places, only when fewer than `SHORTLIST_MIN` match |
| `SHORTLIST_INDOOR_RESERVE` | 4 | indoor places always kept |
| `SHORTLIST_MAX_DISTANCE_KM` / `SHORTLIST_DISTANCE_DECAY_KM` | 40 / 15 | distance filter / -1 point per N km |
| `SHORTLIST_SAME_NAME_RADIUS_KM` | 3 | "Anamudi" vs "Anamudi Peak" counted once within this radius |
| `RECOMMEND_SLOT_MINUTES`, `RECOMMEND_MIN_FACTOR`, `RECOMMEND_MAX_FACTOR`, `RECOMMEND_MAX` | 75, 2.0, 3.0, 40 | how many places to ask for |
| `RECOMMEND_CATEGORY_SHARE` | 0.6 | diversity cap (share of the estimated visits per category) |
| `RECOMMENDER_CACHE` | 0 | `1`: reuse live replies in memory, keyed by preferences + shortlist ids + model + limits; validated on every hit; `recommend.llm` span `meta.cache_hit` |

`recommend(...)` (used by the standalone app) ranks exactly the list it is given: no shortlist, no retry.

## 3. Adapter: recommender → scheduler (`backend/app/services/pipeline.py`)
POIs are loaded by `services/poi_repository.py` from `data/<region>_pois.json` (or `POI_DATA_FILE`) and patched with
`data/overrides/<region>.json` (match by `poi_id` or normalised name; keys `opening_windows [["HH:MM","HH:MM"]]`,
`closed_weekdays [0=Mon..6]`, `entry_cost`, `visit_duration_minutes`, `indoor`, `outdoor`; `source` required: URL or `"estimate"`).
The recommender only sees the §1 contract fields. `subcategory` and `wikidata_id` (when present in the file) are kept
on the backend row for the adapter and the shortlist.

Rain reserve: shortlisted indoor places that the recommender did not return are added to the stored POIs as
replan-only candidates (not given to the first schedule), scored from the Python components only
(`budget_match + weather_suitability` for rain, max 2) with reason `Rain reserve: ...`.

For each recommended place join with POI data by `poi_id` (unknown id or renamed POI → rejected) and create scheduler `POI`:
`id=poi_id; location=Location(lat,lon); poi_type=MAP[category]; preference_score=recommendation_score; is_mandatory=mandatory;
visit_duration_minutes; entry_cost; indoor; outdoor; opening_windows=override or default 09:00–18:00; operating_days=all minus closed_weekdays;
suitable_weather = all, except outdoor-only POIs exclude rain/heavy_rain/storm`.
`MAP` (`CATEGORY_TO_POI_TYPE`): historical→heritage, nature→nature, religious→`subcategory` (church/temple/mosque); without one, temple unless the name says church/cathedral/chapel or mosque/masjid/juma,
museum→museum, adventure→attraction, wildlife→nature, shopping→shopping, viewpoint→viewpoint, beach→beach, leisure→park.
**Start point.** Each day starts at a start point (`/api/plan` `"start": {"lat","lon"}`, default `START_LAT`/`START_LON` =
Munnar town centre). It is not a POI and never a visit: the backend adds it to the travel matrix as `__start__` and sets
`TripRequest.start_location_id="__start__"`; the scheduler (`travel.start_leg`, used by `check_visit_timing` and
`rebuild_route`) then times the first stop after the start leg. Without a matrix entry for the start (old callers) the
first stop starts at `daily_start_time` with no travel, as before.

**Travel matrix** (`backend/app/services/routing.py`): one OSRM `/table` matrix over recommended + rain-reserve POIs +
start point (max `OSRM_MAX_COORDS`=100 coordinates per request; larger sets are chunked into source/destination blocks),
passed to `schedule_trip` and stored with the itinerary; replans reuse it. Minutes = ceil(OSRM seconds / 60), km = metres
/ 1000. Every OSRM response is cached in `.route_cache/` (key = hash of URL, profile, coordinates, query); cached `/table`
responses are indexed per pair, so any subset of warmed POIs needs no network
(`python -m backend.app.services.routing --warm munnar`). `ROUTING_MODE=haversine` or an OSRM failure
(`ROUTING_TIMEOUT_S`=10, `ROUTING_RETRIES`=1) gives straight-line km x `HAVERSINE_ROAD_FACTOR` (1.4) at 30 km/h; a
failure is reported as `source="haversine_fallback"` plus a warning, never silently.

**Multi-day trips** are planned cluster-first (`scheduling/phase1/clustering.py`): places are grouped per day by
travel time (at most ceil(n/days)+1 per day); a place more than 40 min from every day's stops may stay unscheduled.

`TripRequest` from UserPreferences: dates/times parsed; `weather_condition` via aliases (`clear, sunny, cloudy, rain, rainy, heavy_rain, storm, hot, unknown`);
travel_mode aliases (`driving/car/taxi, walking, cycling, transit/bus`); **`budget` = trip budget / number_of_days** (the scheduler enforces budget per
daily route); **`must_visit=[]`** (mandatory POIs are flagged via `POI.is_mandatory`, because `validate_route` checks `request.must_visit` on every day);
`return_to_start=false`; `start_location_id="__start__"`. Bad values → HTTP 422.

## 4. Backend API (`backend/app/api/routes.py`, schemas in `backend/app/schemas/`)
`POST /api/plan`
```json
{"preferences": { ...UserPreferences... }, "region": "munnar", "start": {"lat": 10.0889, "lon": 77.0595}, "include_lunch": true}
```
(`start`, `include_lunch` optional.) Full real example: `docs/examples/plan_response_munnar_3day.json`.
→
```json
{"trace_id":"...","recommender_mode":"live|canned|canned_fallback","cache_hit":false,"candidates":190,"shortlisted":42,
 "rain_reserve":["munnar_064","..."],
 "recommended":[{"poi_id","name","recommendation_score","score_breakdown":{...},"reason","mandatory"}],
 "itinerary":{"itinerary_id":"...","region":"munnar","version":1,
   "days":[{"day":1,"date":"2026-11-03","visits":[{"poi_id","name","category","lat","lon","arrival":"09:00","departure":"09:45",
            "stay_minutes":45,"travel_minutes","travel_km","waiting_minutes","entry_cost","entry_cost_known":false,"indoor","outdoor","mandatory","locked",
            "status":"planned|completed|...","recommendation_score","reason"}],
            "totals":{"cost","distance_km","travel_minutes","unknown_cost_visits"},
            "breaks":[{"type":"lunch","start":"13:00","end":"14:00"}],
            "route":{"geometry":{"type":"LineString","coordinates":[[lon,lat],...]},
                     "legs":[{"from_poi_id":"__start__","to_poi_id":"munnar_108","minutes":9,"km":4.99}, ...],
                     "source":"osrm|cache|haversine|haversine_fallback|straight_line"}}],
   "totals":{"cost","distance_km","travel_minutes"},"budget":5000,"score":0.0,
   "feasible":true,"violations":[],"warnings":[],
   "routing":{"source":"osrm|cache|haversine|haversine_fallback","warning":null},
   "start":{"poi_id":"__start__","lat":10.0889,"lon":77.0595}}}
```
**Lunch break** (`LUNCH_START`=13:00, `LUNCH_MINUTES`=60; request `include_lunch`, default true): no visit and no
travel leg overlaps it. The scheduler knows the break (`TripRequest.lunch_start/lunch_minutes`,
`constraints.after_lunch`): a drive that would cross it starts at the break's end; an arrival before the break with a
visit that would overlap it waits until the break ends (lunch is not counted as `waiting_minutes`). A break that starts
outside the day window is dropped; one that runs past `daily_end_time` is clipped. `check_itinerary` reports any visit
that overlaps a break as a violation. `breaks` is empty when no break applies.

`candidates` = places in the data, `shortlisted` = places sent to the recommender, `rain_reserve` = indoor reserve ids,
`cache_hit` = the live ranking came from `RECOMMENDER_CACHE` (validated again).
**Entry costs:** `entry_cost_known` (per visit and per POI in `/api/pois`) is true only when `data/overrides` sets
`entry_cost`; otherwise `entry_cost` is the fetch engine's 0 default, not a price. `totals.cost` (day and trip) sums known
costs only and `totals.unknown_cost_visits` counts the visits without one.
**Geometry:** `route.geometry` is simplified with Douglas-Peucker at `ROUTE_SIMPLIFY_M` (10 m), ~600 points per day; legs
are unchanged. A 3-day response is ~56 KB.
**CORS:** browser calls are allowed from `CORS_ORIGINS` (default the dashboard dev server on :5173).
Per visit: `stay_minutes` = departure − arrival; `travel_minutes`/`travel_km` = from the previous stop (the start point for
the first visit). Per day `route.legs[i]` is the leg into `visits[i]` (same matrix, so `legs[i].minutes ==
visits[i].travel_minutes`); `route.geometry` is the OSRM road shape (`overview=full`, ~100-4000 points per day) or straight
lines between stops when `route.source` is `straight_line`/`haversine*`. `routing.source` is the matrix source:
`osrm` (fetched), `cache` (from `.route_cache/`), `haversine` (configured), `haversine_fallback` (OSRM failed; warning set).
Errors: 422 invalid input or canned result rejected; 502 live recommender failed after the retry (invalid replies,
unreachable, key missing) and no fallback; 503 POI file missing.
`feasible=false` lists violations from the scheduler plus independent checks (opening hours, day window, weekday closures, total budget, duplicates, missing must-visits).
A visit that is not in the POI data raises (HTTP 500) — it must never happen.

`GET /api/itineraries/{itinerary_id}` → the stored `itinerary` object (404 if unknown).

`POST /api/replan`
```json
{"itinerary_id":"...","disruption":{"type":"weather|closure|delay","poi_id":null,"start":"14:00","end":"17:00","severity":"low|medium|high","weather":"rain"},
 "day":1,"consent":true,"completed_poi_ids":[],"locked_poi_ids":[]}
```
→ `{"trace_id","status":"applied|proposal|unchanged","affected_poi_ids":[...],"changes":[{"action":"removed|added|moved","day","poi_id","name","from":"HH:MM|null","to":"HH:MM|null"}],"message","itinerary":{...version+1...}}`
Rules: visits that are completed or end before `start` form a frozen prefix (exact times kept); affected (weather) = if any
remaining unsuitable visit overlaps the window, every remaining unsuitable visit ending after `start` (the repair applies
the new weather to the rest of the day, KNOWN_ISSUES #19), otherwise none; the `poi_id` (closure; required, never re-inserted), or overlapping the window (delay). Mandatory/locked affected visits
are kept with a warning; other remaining visits are locked during repair; candidates exclude POIs used on other days. `consent:false` returns a *proposal* only
(nothing stored); scheduling is seeded (`SCHEDULER_SEED`), so accepting reproduces the proposal.

`POST /api/simulate/rain` `{"itinerary_id","day":1,"start":"14:00","end":"17:00","severity":"high","consent":false,"completed_poi_ids":[]}` → same as replan
(weather `heavy_rain` if severity high, else `rain`).
`GET /api/pois?region=munnar` → POI list (§1 fields + `opening_windows`, `closed_weekdays`, `override_source`).
`GET /api/weather?lat=&lon=&day=YYYY-MM-DD[&start=HH:MM&end=HH:MM]` → `{provider:"open-meteo|mock", condition, hourly:[{at, condition, precipitation_mm}]}` (`WEATHER_MODE=live|mock`).
`GET /api/health` → `{status, recommender_mode, weather_mode}`; `GET /health` → `{status, service}`.

## 5. Observability (see MONITORING.md; `backend/app/observability.py`)
Span: `{"trace_id","span_id","parent_id","stage","component","status":"ok|error","started_at","duration_ms","input":{},"output":{},"meta":{}}`
(input/output redacted and truncated to 2 KB; errors in `meta.error`, LLM rejects flag `meta.rejected`).
`POST /trace` (202) stores an external span; `GET /api/traces?trace_id=&limit=` lists the ring buffer; `WS /ws/traces` streams new spans.

## 6. Scheduler disruption (`Disruption` in `scheduling/models.py`)
API `disruption` → `Disruption(reason, affected_poi_ids, new_weather)`. Called as
`replan_trip(itinerary, disruption, pois, travel_matrix, day_number, alns_config, destroy_config=DestroyConfig(removal_count=len(affected)), stage_hook)`.
`schedule_trip` / `replan_trip` accept an optional `stage_hook(name)` context manager used for spans (`schedule.phase1|alns|local_search`, `replan.alns`).
