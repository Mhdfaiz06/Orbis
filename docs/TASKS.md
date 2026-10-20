# TASKS.md

Priority: **P0** demo-blocking · **P1** demo-polish · **P2** after demo. Owner = fill in. Tick `[x]` when done + note what was verified.

## Phase 0 — Foundation
- [ ] P0 Review & merge PR `feature/fetch-engine` — run Munnar once with internet; check Wikidata class IDs return sensible rows. Owner:
- [ ] P0 Install pytest; run full `pytest tests/` (scheduler 92 tests + fetch_engine). Owner:
- [ ] P0 Add `requirements.txt` + `.env.example` for the recommender (or use root). Owner:
- [ ] P1 Rename `Trip planner llm/` → `recommender/` (import paths/tests). Owner:
- [ ] P1 Refresh `AGENTS.md` / `.github/copilot-instructions.md` (they say nothing is implemented). Owner:
- [ ] P1 Add `GET /health` to every service. Owner:

## Phase 1 — Pipeline (P0 unless noted)
- [ ] Generate `data/munnar_pois.json`; spot-check 20 POIs on a map; review `UNCATEGORISED` list with `--llm`. Acceptance: ≥40 usable POIs, ≥6 categories. Owner:
- [ ] Hand-curate/patch demo POIs: real opening windows, entry costs, durations for the ~15 headline Munnar places (`data/overrides/munnar.json`, merged at export). Owner:
- [ ] Recommender run on real data; fix prompt/validator issues; keep a canned fallback response. Owner:
- [ ] Adapter `backend/app/services/pipeline.py` (see API_CONTRACTS §3) + tests. Owner:
- [ ] `POST /api/plan` (pydantic schemas in `backend/app/schemas/`, routes in `backend/app/api/`) + tests. Owner:
- [ ] `POST /api/replan` + `POST /api/simulate/rain`; verify locked/completed visits preserved. Owner:
- [ ] Weather service: Open-Meteo forecast → `WeatherCondition`; env switch for mock weather. Owner:
- [ ] Itinerary persistence (in-memory dict for demo; Postgres table later). Owner:
- [ ] P1 Replace Haversine travel time with road-adjusted factor (×1.4) or OSRM. Owner:

## Phase 2 — UI & observability
- [ ] Trace emitter util (`backend/app/observability.py`) used by each stage. Owner:
- [ ] Observability Gateway: `POST /trace`, `WS /ws/traces`, in-memory ring buffer (Postgres later). Owner:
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
