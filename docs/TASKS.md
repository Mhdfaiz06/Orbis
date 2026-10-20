# TASKS.md

Priority: **P0** demo-blocking · **P1** demo-polish · **P2** after demo. Owner = fill in. Tick `[x]` when done + note what was verified.

## Phase 0 — Foundation
- [ ] P0 Review & merge PR `feature/fetch-engine` — run Munnar once with internet; check Wikidata class IDs return sensible rows. Owner:
  - PR #3 merged. Live Munnar run attempted 2026-10-20: overpass-api.de HTTP 502 ×3, overpass.kumi.systems timeouts ×3 → **no live data yet**; retry later.
- [x] P0 Install pytest; run full `pytest tests/` (scheduler 92 tests + fetch_engine). Owner:
  - `pytest -q` → 225 passed on Python 3.11 (scheduler + fetch engine 104, recommender 68, backend 53). requirements.txt trimmed to direct deps (old numpy/pandas pins needed Py ≥3.12 and were unused).
- [x] P0 Add `requirements.txt` + `.env.example` for the recommender (or use root). Owner:
  - Root requirements.txt (adds openai, httpx) and .env.example (RECOMMENDER_MODE, WEATHER_MODE, …).
- [x] P1 Rename `Trip planner llm/` → `recommender/` (import paths/tests). Owner:
  - Package with relative imports; tests in `tests/recommender/`; key checked lazily (no key needed to import).
- [ ] P1 Refresh `AGENTS.md` / `.github/copilot-instructions.md` (they say nothing is implemented). Owner:
- [x] P1 Add `GET /health` to every service. Owner:
  - recommender `/health`, backend `/health` + `/api/health` (tested).

## Phase 1 — Pipeline (P0 unless noted)
- [ ] Generate `data/munnar_pois.json`; spot-check 20 POIs on a map; review `UNCATEGORISED` list with `--llm`. Acceptance: ≥40 usable POIs, ≥6 categories. Owner:
- [ ] Hand-curate/patch demo POIs: real opening windows, entry costs, durations for the ~15 headline Munnar places (`data/overrides/munnar.json`, merged at export). Owner:
  - Mechanism done (merged at backend load, by id or name; tested). Starter file has 10 places, **all values `"source": "estimate"` — verify and add URLs**.
- [ ] Recommender run on real data; fix prompt/validator issues; keep a canned fallback response. Owner:
  - Canned fallback done (`RECOMMENDER_MODE=canned`, validated). Live Gemini call **not run** (no key in this environment; no real data). max_tokens raised 1000→4000 for larger POI lists.
- [x] Adapter `backend/app/services/pipeline.py` (see API_CONTRACTS §3) + tests. Owner:
  - Category map asserted against fetch_engine's export vocabulary; tests in `tests/backend/test_adapter.py`.
- [x] `POST /api/plan` (pydantic schemas in `backend/app/schemas/`, routes in `backend/app/api/`) + tests. Owner:
  - Grounding/opening-hours/budget checks tested on fixture; ~0.6 s for 2 days on the 14-POI sample via uvicorn.
- [x] `POST /api/replan` + `POST /api/simulate/rain`; verify locked/completed visits preserved. Owner:
  - Tested: completed visit keeps exact times, locked visit kept, outdoor→indoor swap, consent=false not stored, closure, day-2 dates.
- [x] Weather service: Open-Meteo forecast → `WeatherCondition`; env switch for mock weather. Owner:
  - `GET /api/weather`; parsing tested with a fake session. **Live Open-Meteo call not run.** Not yet used automatically by plan/replan (monitor's job, Prompt 4).
- [x] Itinerary persistence (in-memory dict for demo; Postgres table later). Owner:
  - `ItineraryRepository` protocol + in-memory impl; `GET /api/itineraries/{id}`.
- [ ] P1 Replace Haversine travel time with road-adjusted factor (×1.4) or OSRM. Owner:

## Phase 2 — UI & observability
- [x] Trace emitter util (`backend/app/observability.py`) used by each stage. Owner:
  - All MONITORING plan stages + replan stages (agent.impact, replan.alns, validate.itinerary, notify) emitted; tested.
- [x] Observability Gateway: `POST /trace`, `WS /ws/traces`, in-memory ring buffer (Postgres later). Owner:
  - Inside the backend app; WS tested with TestClient.
- [ ] Dashboard (Vite + React + TS): live trace list, React Flow pipeline graph with stage status/timings, Leaflet map of itinerary before/after. Owner:
- [ ] Flutter app: preferences form, itinerary timeline + map, disruption banner with Accept/Decline. Owner:
- [ ] P1 Polishing: loading states, error toasts, app icon, dark theme. Owner:

## Phase 3 — Agentic monitoring
- [ ] n8n workflow: cron → Open-Meteo → normalise → POST to monitor service. Owner:
- [ ] LangGraph graph: ingest → impact analyzer (which visits affected?) → decide → call `/api/replan` (propose) → notify. Owner:
- [ ] Consent flow: push/poll to app; Accept → `consent:true`. Owner:
- [ ] Closure signal source (manual toggle for demo; Google Places `businessStatus` later). Owner:

## Phase 4 — Data & quality (P2)
- [ ] Google Places density-triggered backfill (keep only place_id/coords). Owner:
- [ ] Climate/hazard enrichment (`enrichment/climate_hazard.py`) + seasonal suitability. Owner:
- [ ] Move conflation to PostGIS (`ST_DWithin` + `pg_trgm`) and run via `--db`. Owner:
- [ ] Scheduled refresh (n8n/cron) and `route_corridor.py`. Owner:
- [ ] More regions; region picker in app. Owner:

## Phase 5/6 — Evaluation, report, presentation (P2)
- [ ] Evaluation script: feasibility, hallucination (0), score vs greedy baseline, replan latency, dedup precision. Owner:
- [ ] Replace the mismatched bibliography in the report (diabetic-retinopathy refs). Owner:
- [ ] Update report Chapters 6–8 with real results; screenshots. Owner:
- [ ] Docker compose for one-command demo; backup screen recording; slides. Owner:
