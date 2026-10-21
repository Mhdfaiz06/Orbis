# ARCHITECTURE.md

## End-to-end flow
```
Flutter app ──► Backend API (FastAPI) ──► Pipeline service
                                              │
   1 Fetch engine  ──► POI store (Postgres/PostGIS or data/*.json)
   2 Recommender   ──► Gemini (scores ONLY the candidate list) ──► validator
   3 Adapter       ──► maps recommender output → scheduler POI / TripRequest
   4 Scheduler     ──► Phase1 insertion → Phase2 ALNS → Phase3 local search → Itinerary
   5 Itinerary persisted + returned to app

Monitor loop:  n8n (cron) ─► weather/closure APIs ─► LangGraph Impact Analyzer ─► POST /api/replan (consent-gated)
Observability: each stage ─► POST /trace ─► Gateway (FastAPI, WS /ws/traces, Postgres) ─► React dashboard
```

## Module responsibilities & boundaries
| Module | Owns | Must not |
|---|---|---|
| fetch_engine | retrieve, normalise, conflate, categorise, store/export POIs | call the LLM for facts; invent places |
| recommender | semantic relevance + explanation of *given* POIs | add/alter POIs, coordinates, costs |
| scheduler | feasibility, ordering, timing, replan | use the LLM |
| monitor | detect & assess disruption, trigger replan | modify itinerary directly (must call scheduler) |
| app | UI, consent | contain business logic |

## Fetch engine internals
`sources/{osm,wikidata,google}_source.py` → `RawPOI` → `dedup.deduplicate` (Tier 1 exact id; Tier 2 ≤50 m & trigram ≥0.4, pg_trgm-equivalent) →
`enrichment/llm_categorize.py` (rules, then optional Gemini constrained to taxonomy) → `export.py` / `db.py` (upsert on `poi_key`).
`http.py` retries and caches responses in `.fetch_cache/` (offline demo).
Planned: `enrichment/climate_hazard.py` (CHIRPS/WorldClim overlay), `sources/route_corridor.py`, Google density-triggered backfill, scheduled refresh.

## Recommender scoring (0–9 + weather)
interest 0–3, category 0–2, must_visit 0–2, relevance 0–1 (LLM) · budget 0–1, weather 0–1 (Python). Validator rejects unknown ids, out-of-range, duplicates.

## Scheduler
TOPTW. Phase 1 constructive insertion; Phase 2 ALNS (destroy: random/worst/related; repair: greedy/regret-2/regret-3/random; adaptive weights; simulated-annealing acceptance); Phase 3 relocate/swap/2-opt.
Entry points: `schedule_trip(pois, request, ...) -> SchedulingResult`, `replan_trip(current_itinerary, disruption, pois, day_number, ...) -> SchedulingResult`.
Travel times: Haversine now (`travel.py`); upgrade to OSRM/Google Directions later.

## Data stores
Postgres (Supabase): `fetched_pois` written by the fetch engine (see `fetch_engine/schema.sql`; kept apart from the hand-designed `pois` + `kerala_districts` tables already in the project), later `itineraries`, `disruptions`, `traces`. For the demo JSON files are acceptable.

## Deployment (demo)
Local: backend :8000 (calls the recommender in-process and hosts the trace gateway), optional standalone recommender :8001, dashboard :5173, n8n :5678 (docker), optional Supabase. Backend demo: `scripts/demo_backend.sh` (see DEMO_PLAN).

## Decisions log
- Flutter over React Native: already committed in submitted report; one codebase for Android demo.
- Gemini for ranking/categorising; one provider, one key.
- In-memory conflation for the demo; move to PostGIS `ST_DWithin` + `pg_trgm` in SQL once volumes grow.
- Observability via own gateway + React dashboard (LangSmith optional) because the audience needs a visual of request/agent flow.
