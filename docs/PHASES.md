# PHASES.md — Roadmap

Dates are targets; adjust to the review calendar. Each phase ends with something demonstrable.

## Phase 0 — Foundation (now, ~1–2 days)
Merge `feature/fetch-engine`; fix repo hygiene (requirements, `.env.example`, rename `Trip planner llm/` → `recommender/`, update stale AGENTS/copilot docs); all tests green in CI-less local run.
**Exit:** `pytest` passes; Munnar JSON generated once and cached.

## Phase 1 — Core pipeline prototype (≈1 week) ← **demo-critical**
Data → recommender → adapter → scheduler → `/api/plan` and `/api/replan` working via curl/Swagger with Munnar data and a "simulate rain" disruption.
**Exit:** one command returns a valid 2-day Munnar itinerary; replan swaps outdoor stops under rain.

## Phase 2 — Demo UI + observability (≈1 week, parallel with late Phase 1)
Flutter 3 screens (preferences → itinerary → replan prompt) and React dashboard (live trace flow, map before/after).
**Exit:** full demo script (docs/DEMO_PLAN.md) runs end-to-end on a laptop + Android device/emulator.

## Phase 3 — Agentic monitoring (≈1 week)
n8n cron → Open-Meteo/closure checks → LangGraph Impact Analyzer (+ consent-gated replan) replacing the simulated button; replanning triggered automatically.
**Exit:** changing mock weather in n8n produces a replan proposal in the app within one polling interval.

## Phase 4 — Data quality & enrichment
Real opening hours/costs where available, Google density-triggered backfill, climate/hazard overlay (CHIRPS/WorldClim), PostGIS-side conflation, scheduled refresh, more regions, OSRM travel times.

## Phase 5 — Evaluation & report
Metrics: feasibility rate, hallucination rate (expect 0), score vs baseline (greedy), replan latency, dedup precision on a hand-labelled sample, user study (small). Update report Chapters 6–8, fix bibliography.

## Phase 6 — Hardening & presentation
Error handling, auth (if any), deployment (docker compose), demo recording, slides, viva Q&A prep.

## Parallel tracks (suggested split — confirm among yourselves)
- Data & integration: fetch engine, adapter, API, dashboard gateway.
- Recommender: prompt quality, validator, requirements, evaluation.
- Scheduler: API surface, replan scenarios, travel-time upgrade, performance.
- App/Agents: Flutter UI, n8n/LangGraph flows.
