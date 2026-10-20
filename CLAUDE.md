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
| 1 | Data fetch engine | `fetch_engine/` | **Implemented on branch `feature/fetch-engine`** (offline-tested; live APIs/DB untested) |
| 2 | LLM recommender (Gemini) | `Trip planner llm/` (rename pending) | Working FastAPI (`/recommend`, `/recommend-demo`), tests present; needs requirements/.env.example |
| 3 | Scheduler (TOPTW, ALNS) | `backend/app/scheduling/` | Algorithms done, 92 tests (need `pytest`); **no HTTP API yet** |
| 4 | Agentic monitor (n8n+LangGraph) | not in repo | **Not started in repo** (only a dummy-replanner prototype exists outside) |
| 5 | Mobile app (Flutter) | not in repo | **Not started** |
| 6 | Observability dashboard (React) | not in repo | **Not started** |

## Repo layout
```
fetch_engine/      sources/ (osm, wikidata, google), dedup.py, enrichment/, export.py, db.py, schema.sql, pipeline.py (CLI)
Trip planner llm/  FastAPI recommender: main, models, prompt, recommendation, scoring, weather_scoring, validator, data/
backend/app/       main.py (hello-world FastAPI), scheduling/ (models, travel, constraints, scoring, phase1, phase2, scheduler)
tests/             scheduler tests + test_fetch_engine.py
docs/              PROJECT, ARCHITECTURE, PHASES, TASKS, DEMO_PLAN, API_CONTRACTS, MONITORING, KNOWN_ISSUES
```

## Commands
```bash
pip install -r requirements.txt            # UTF-8 now; includes requests, psycopg, pytest
cp .env.example .env                       # fill GEMINI_API_KEY (+ DATABASE_URL, GOOGLE_PLACES_API_KEY optional)
python -m fetch_engine.pipeline --region munnar --llm --out data/munnar_pois.json
python -m unittest tests.test_fetch_engine -v      # fetch engine, offline
pytest tests/                                      # scheduler + fetch engine (needs pytest)
uvicorn backend.app.main:app --reload              # backend (scheduler API to be added)
cd "Trip planner llm" && uvicorn main:app --reload # recommender (needs GEMINI_API_KEY)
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
- The fetch engine exports recommender-vocabulary categories (`historical, nature, religious, museum, adventure, wildlife, shopping, viewpoint, beach, leisure`); mapping lives in `fetch_engine/export.py`.
- Exact JSON shapes: `docs/API_CONTRACTS.md`.

## Current priority
**Build a viable demo prototype** (see `docs/DEMO_PLAN.md`): Munnar data → recommend → schedule → show itinerary → simulate rain → replan → show trace on dashboard.
Work the list in `docs/TASKS.md` top-down; P0 items first.

## Known traps
See `docs/KNOWN_ISSUES.md` (stale `.github/copilot-instructions.md`, folder name with spaces, two LLM providers, report bibliography mismatch, etc.).
