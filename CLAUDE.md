# CLAUDE.md — Orbis / Dynamic Smart Tourism Planner

Read this first. It is the single source of truth for AI assistants and teammates working in this repo.
Deeper detail: `INSTRUCTIONS.md` (how to work), `docs/` (concept, architecture, phases, tasks, demo, contracts).

## What this project is
Final-year BTech CSE capstone (Saintgits College of Engineering; guide Dr. Pratheep Kumar). A **Kerala-focused AI travel
planner** that builds a personalised, feasible multi-day itinerary and **re-plans it automatically** when conditions change
(rain, closures, delays). Team: Mohammed Faiz, Lakshmi Krishna V R, Meenakshi Jeevan, Vinayak A S.

Core principle — **the LLM never invents places or numbers**:
1. Deterministic data fetch → verified POIs (OSM, Wikidata, optional Google Places).
2. LLM only *ranks/explains* a given candidate list (semantic scoring, constrained JSON, validated).
3. Deterministic optimiser (TOPTW via ALNS) builds the schedule — all coordinates/times come from data, not the LLM.
4. Agentic monitor (n8n + LangGraph) watches weather/closures and asks the optimiser to re-plan, with user consent.

## Pipeline & modules (status as of 2026-10-20)
| # | Module | Location | Status |
|---|--------|----------|--------|
| 1 | Data fetch engine | `fetch_engine/` | Merged to `main` (PR #3), offline-tested; live run failed 2026-10-20 (Overpass 502/timeouts), DB untested |
| 2 | LLM recommender (Gemini) | `recommender/` | Package; `RECOMMENDER_MODE` = `live` or `canned`, validator on both; FastAPI `/recommend`, `/health`. Live Gemini call not yet run |
| 3 | Scheduler (TOPTW, ALNS) | `backend/app/scheduling/` | Algorithms done |
| 3b | Backend API + adapter + traces | `backend/app/{api,schemas,services}/`, `observability.py` | `/api/plan`, `/api/replan`, `/api/simulate/rain`, `/api/pois`, `/api/weather`, `/api/traces`, `WS /ws/traces`; offline demo `scripts/demo_backend.sh` works (canned + mock) |
| 4 | Agentic monitor (n8n+LangGraph) | not in repo | **Not started in repo** (only a dummy-replanner prototype exists outside) |
| 5 | Mobile app (Flutter) | not in repo | **Not started** |
| 6 | Observability dashboard (React) | not in repo | **Not started** |

## Repo layout
```
fetch_engine/      sources/ (osm, wikidata, google), dedup.py, enrichment/, export.py, db.py, schema.sql, pipeline.py (CLI)
recommender/       service (mode switch), canned, recommendation (Gemini), prompt, scoring, weather_scoring, validator, main (FastAPI), data/
backend/app/       main.py, config.py, observability.py, api/routes.py, schemas/, services/ (poi_repository, pipeline=adapter,
                   planner, itinerary_store, weather), scheduling/ (models, travel, constraints, scoring, phase1, phase2, scheduler)
data/overrides/    curated per-region facts (munnar.json — estimates)
scripts/           demo_backend.sh, show_itinerary.py
tests/             scheduler tests, test_fetch_engine.py, recommender/, backend/, fixtures/
docs/              PROJECT, ARCHITECTURE, PHASES, TASKS, DEMO_PLAN, API_CONTRACTS, MONITORING, KNOWN_ISSUES
```

## Commands
```bash
pip install -r requirements.txt            # UTF-8 now; includes requests, psycopg, pytest
cp .env.example .env                       # fill GEMINI_API_KEY (+ DATABASE_URL, GOOGLE_PLACES_API_KEY optional)
python -m fetch_engine.pipeline --region munnar --llm --out data/munnar_pois.json
python -m unittest tests.test_fetch_engine -v      # fetch engine, offline
pytest -q                                          # everything, offline (225 tests)
bash scripts/demo_backend.sh                       # offline demo: plan -> simulate rain -> replan -> traces
RECOMMENDER_MODE=canned WEATHER_MODE=mock uvicorn backend.app.main:app --reload   # backend API (:8000/docs)
uvicorn recommender.main:app --port 8001           # standalone recommender (live mode needs GEMINI_API_KEY)
```

## Hard rules
- **No secrets in git.** Keys come from `.env` (git-ignored); `.env.example` documents them. Fail loudly if a key is missing.
- **Never let the LLM produce coordinates, opening hours, prices or place names that are not in the input list.** Validate every LLM reply against the input POI ids and the fixed schema; reject, don't repair silently.
- No silent exception swallowing; no invented providers/persistence — use the stack below.
- Do not store Google Places content beyond `place_id`, name and coordinates (ToS).
- Keep retrieval / normalisation / dedup / enrichment / output separate (see `fetch_engine/`).
- Tests must not call live services (mock or use fixtures). Document any command you could not run.
- Preserve unrelated worktree changes; don't commit unless asked; branch off `main` (never push straight to it).

## Stack (decided)
Python 3.11+ · FastAPI · Pydantic · Supabase Postgres + PostGIS + pg_trgm (psycopg v3) · Gemini via OpenAI-compatible endpoint
(`gemini-3.5-flash-lite`) · n8n + LangGraph · Flutter (mobile; already committed in the submitted report) ·
React + TypeScript + Vite + React Flow + Recharts (dashboard).

## Taxonomy & contracts (do not drift)
- Orbis 10 categories: `heritage_monument, natural_landscape, worship_site, museum_gallery, adventure_sports, wildlife_reserve, local_market, viewpoint, beach_waterfront, urban_leisure`.
  `worship_site` carries a `subcategory` (`church | temple | mosque`) - a field, not extra categories.
- The fetch engine exports recommender-vocabulary categories (`historical, nature, religious, museum, adventure, wildlife, shopping, viewpoint, beach, leisure`); mapping lives in `fetch_engine/export.py`.
- Exact JSON shapes: `docs/API_CONTRACTS.md`.

## Current priority
**Build a viable demo prototype** (see `docs/DEMO_PLAN.md`): Munnar data → recommend → schedule → show itinerary → simulate rain → replan → show trace on dashboard.
Work the list in `docs/TASKS.md` top-down; P0 items first.

## Known traps
See `docs/KNOWN_ISSUES.md` (stale `.github/copilot-instructions.md`, folder name with spaces, two LLM providers, report bibliography mismatch, etc.).
