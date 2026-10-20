# CLAUDE_CODE_PROMPTS.md — Paste these into Claude Code, in order

Run each prompt in a fresh Claude Code session started in the repo root. Finish and review one before starting the next.
Prompt 0 is shared context (already covered if Claude reads CLAUDE.md, but paste it first each time).

---

## PROMPT 0 — Shared preamble (put at the top of every prompt)

```
You are working on Orbis, the "Dynamic Smart Tourism Planner" (BTech capstone, Kerala). Before doing anything:
1. Read CLAUDE.md, INSTRUCTIONS.md, then docs/ARCHITECTURE.md, docs/API_CONTRACTS.md, docs/TASKS.md, docs/DEMO_PLAN.md, docs/KNOWN_ISSUES.md.
2. Run `git status`, `git branch -a`, `git log --oneline -10`. Work on a new branch off the latest main (after the fetch-engine PR is merged; if it is not merged yet, branch off feature/fetch-engine). Never commit directly to main. Do not commit or push until I say so, except that at the end you should leave the work committed on your branch and tell me the branch name.
3. Follow the Hard Rules in CLAUDE.md exactly: no secrets in git, the LLM never invents places/coordinates/hours/prices, validate LLM output against input ids, no silent exception swallowing, tests never call live services, report honestly what you could and could not run.
4. Use the task list tool to plan, work the steps in order, and verify each step (run the tests/commands) before moving on. If something in the docs contradicts the code, trust the code, fix the doc in the same change, and tell me.
5. Be concise in your messages. At the end give: files changed, commands run with results, what is NOT verified, and the next step.
```

---

## PROMPT 1 — Backend pipeline: data → recommend → schedule → replan (DEMO-CRITICAL)

```
[Paste PROMPT 0]

GOAL
Make the backend produce a real itinerary and a replan over HTTP, using Munnar data, so the demo can run end-to-end without the mobile app.

CONTEXT YOU MUST CONFIRM FIRST (read the code, don't assume)
- Scheduler: backend/app/scheduling/scheduler.py has schedule_trip(pois, request, ...) -> SchedulingResult and replan_trip(current_itinerary, disruption, pois, day_number, ...) -> SchedulingResult. Read models.py (POI, POIType, Location, TimeWindow, TripRequest, Itinerary, Route, Visit, Disruption, WeatherCondition) and SchedulingResult fully.
- Recommender: "Trip planner llm/" (FastAPI; main.py, models.py, recommendation.py, validator.py). POST /recommend takes two body params: user_preferences and pois. It uses GEMINI_API_KEY and model gemini-3.5-flash-lite through the OpenAI-compatible endpoint.
- Fetch engine: fetch_engine/ exports data/munnar_pois.json in the recommender POI format (python -m fetch_engine.pipeline --region munnar --offline|--llm).

TASKS (in order)
1. Repo hygiene: rename "Trip planner llm/" to recommender/ as a proper package (fix imports, tests, run commands, docs). Add root requirements coverage for it (openai, pydantic, fastapi, etc.), keep requirements.txt UTF-8. Add GET /health to the recommender and to backend/app/main.py.
2. Turn the recommender into an importable service function (keep the FastAPI app working) so the backend can call get_recommendations(...) in-process, with an env switch RECOMMENDER_MODE=live|canned. "canned" returns a deterministic response built from the POI list (score by simple category/interest match) so the demo works with no Gemini key/internet. The validator must still run on both paths.
3. Create backend/app/services/pipeline.py implementing the adapter in docs/API_CONTRACTS.md §3: recommender output + POI json -> scheduler POI list + TripRequest. Use a single explicit category->POIType mapping table with a unit test that asserts every recommender category is mapped. Default opening_windows 09:00-18:00 unless overridden. Add data/overrides/munnar.json support (merge by poi name or id: opening windows, entry_cost, visit_duration_minutes) and create a starter overrides file for the ~10 most famous Munnar places using only values you can justify; mark guesses with "source":"estimate" and tell me which are estimates.
4. Create backend/app/schemas/ (Pydantic request/response models) and backend/app/api/ routes:
   - POST /api/plan  (preferences + region -> itinerary JSON per docs/API_CONTRACTS.md)
   - POST /api/replan (itinerary_id + disruption + day + consent -> new itinerary + changes diff; consent=false returns a proposal and does not persist)
   - POST /api/simulate/rain (builds a rain disruption for a given day/time window and calls replan)
   - GET /api/pois?region=munnar, GET /api/health
   Itineraries are stored in an in-memory repository behind a small interface (so Postgres can replace it later). Locked/completed visits must be preserved on replan; prove it with a test.
5. Weather: backend/app/services/weather.py using Open-Meteo (no key) behind an interface, with WEATHER_MODE=live|mock. Map forecast to WeatherCondition. Mock mode returns configurable conditions.
6. Observability hooks (needed by the dashboard later): backend/app/observability.py with a span() context manager that records {trace_id, span_id, parent_id, stage, component, status, started_at, duration_ms, input(truncated 2KB), output(truncated 2KB)} into an in-memory ring buffer, exposes GET /api/traces and WS /ws/traces, and POST /trace. Wrap each pipeline stage using the stage names in docs/MONITORING.md. Emitting must never break the request (catch+log, don't swallow silently).
7. Tests (no live network): adapter mapping, /api/plan with canned recommender + fixture POIs, /api/replan preserving locked visits and swapping outdoor stops under rain, consent=false proposal, trace emission, validator rejecting an unknown poi_id from a faked LLM reply. Use FastAPI TestClient.
8. Add scripts/demo_backend.sh (or a Makefile target) that starts the backend and runs curl calls for plan -> simulate rain -> replan against data/munnar_pois.json, and docs/DEMO_PLAN.md "Run" section updated to the real commands.
9. Update docs: API_CONTRACTS.md (actual shapes), TASKS.md (tick what is done, note what was verified), KNOWN_ISSUES.md, CLAUDE.md status table.

ACCEPTANCE
- `pytest -q` passes (report counts). `uvicorn backend.app.main:app` starts; the demo script returns a valid 2-day Munnar itinerary, then a replan with a visible diff, in canned+mock mode with no internet.
- With GEMINI_API_KEY set and RECOMMENDER_MODE=live, one real call works (if you cannot run it, say so explicitly).
- Every POI in an itinerary exists in the input data; no itinerary violates opening hours or the budget.
Do not build the Flutter app, dashboard UI, or n8n/LangGraph in this task.
```

---

## PROMPT 2 — Observability dashboard (React)

```
[Paste PROMPT 0]

GOAL
Build the monitoring dashboard in dashboard/ (Vite + React + TypeScript) that visualises the request flow, agent flow and internals using the backend's /api/traces, /ws/traces and /api/pois endpoints (see docs/MONITORING.md). Read the actual backend observability code first and match its schema.

TASKS
1. Scaffold dashboard/ (Vite, React 18, TS strict, TanStack Query, React Flow, Recharts, Leaflet via react-leaflet). Pin exact versions. API base URL from VITE_API_URL.
2. Pages: (a) Live Flow — React Flow graph of the pipeline stages with colour by status and latency badges, updating from the WebSocket, click a node to see truncated input/output JSON; (b) Trace Timeline — waterfall per trace_id with a trace picker; (c) Itinerary Map — before/after replan with diff highlighting, per-day tabs; (d) Health — service status, POI count, LLM validation rejects, last errors; (e) LLM panel — score breakdown per recommended place.
3. A "Run demo" panel with buttons: Generate plan (Munnar 2 days), Simulate rain, Accept replan — calling the backend, so the whole demo can be driven from the dashboard if the app is not ready.
4. Handle empty/disconnected/error states; auto-reconnect WebSocket; light+dark theme; readable at projector resolution.
5. Never display secrets; redact fields named key/token/authorization.
6. Add dashboard/README.md and the run commands to docs/DEMO_PLAN.md. Provide `npm run build` and `npm run typecheck` and run them.

ACCEPTANCE: with the backend running in canned+mock mode, clicking Generate plan makes the stage nodes light up in order with timings; Simulate rain shows the diff on the map. Tell me exactly what you verified (build/typecheck vs. actually driving it in a browser — you may use the pre-installed Playwright/Chromium to screenshot).
```

---

## PROMPT 3 — Flutter app (3 screens)

```
[Paste PROMPT 0]

GOAL
Create the Flutter app in app/ for the demo: Preferences -> Itinerary -> Disruption/Replan. It only calls the backend REST API (docs/API_CONTRACTS.md); no business logic in the app.

TASKS
1. flutter create app (Android first; web build must also run for the demo), package name from the project, Riverpod or Provider for state, dio/http for API, flutter_map (OpenStreetMap tiles) for the map. API base URL via --dart-define=API=...
2. Screen 1 Preferences: destination (Munnar fixed for now), dates, days, budget, interests chips (nature, tea heritage, adventure, culture, food, photography), group size, accessibility toggle, daily start/end time. Build the UserPreferences JSON exactly as the backend expects.
3. Screen 2 Itinerary: day tabs, timeline of visits (time, name, travel minutes, "why recommended"), map with markers and route polyline, totals (cost, distance, score).
4. Screen 3 Disruption: banner when a replan proposal exists ("Rain affects N stops — replan?"), Accept / Decline calling /api/replan with consent, and a diff view of what changed. Include a hidden/debug "Simulate rain" button calling /api/simulate/rain for the demo.
5. Loading, error and offline states; no hard-coded secrets; widget tests for the preference->JSON mapping and the itinerary parsing using the sample JSON from the backend.
6. Run `flutter analyze` and `flutter test` and report results. If the Flutter SDK is not installed in this environment, say so, still write the code carefully, and list exactly what must be run on a machine with Flutter.
```

---

## PROMPT 4 — Agentic monitor (n8n + LangGraph)

```
[Paste PROMPT 0]

GOAL
Replace the "Simulate rain" button with real monitoring: n8n polls conditions, a LangGraph Impact Analyzer decides whether the current itinerary is affected, and a consent-gated replan is proposed through the existing /api/replan.

TASKS
1. monitor/ Python service (FastAPI): POST /monitor/events accepts normalised events {type: weather|closure|delay, region, start, end, severity, payload}. GET /monitor/health.
2. LangGraph graph (monitor/graph.py): nodes ingest -> impact_analyzer -> decide -> propose_replan -> notify. impact_analyzer first runs DETERMINISTIC checks (which planned visits overlap the event window and are outdoor/affected); an LLM (Gemini, same client/env as the recommender) may only write the human-readable explanation and a confidence — it must not choose places. decide uses explicit thresholds. propose_replan calls /api/replan with consent=false and stores the proposal. Emit trace spans (docs/MONITORING.md) per node using the LangGraph stream events.
3. n8n: export a workflow JSON in monitor/n8n/ (cron every N minutes -> Open-Meteo HTTP node for each active itinerary location -> Function node to normalise -> HTTP POST to /monitor/events), plus docker-compose.yml for n8n and instructions. Include a manual-trigger variant with mock weather for the demo.
4. Proposal API: GET /api/proposals?itinerary_id=, POST /api/proposals/{id}/accept|decline (accept calls replan with consent=true). The app/dashboard poll this.
5. Tests with mocked LLM and fixture events: affected vs unaffected itinerary, severity threshold, LLM unavailable -> deterministic explanation fallback, no replan without consent.
6. Update docs and tick TASKS.md; state exactly what was and wasn't run (n8n/docker may be unavailable here).
```

---

## PROMPT 5 — Evaluation, hardening, report numbers

```
[Paste PROMPT 0]

GOAL
Produce the numbers and polish for the final report and viva.

TASKS
1. scripts/evaluate.py: over N random preference profiles on Munnar (seeded) compute: itinerary feasibility rate, hallucinated-place rate (must be 0), mean score vs a greedy nearest-neighbour baseline and vs a random baseline, ALNS improvement over Phase-1, plan latency and replan latency (p50/p95), and dedup stats from the fetch engine (raw -> merged, per-source counts). Output results/metrics.json and results/metrics.md with tables ready to paste into LaTeX.
2. A small hand-labelled sample (20 pairs) for dedup precision/recall; document the labelling in docs/EVALUATION.md.
3. Error-handling pass across API (clear status codes, validation messages), add structured logging, a docker-compose.yml that starts backend + dashboard (+ n8n), and update the README with the final run guide.
4. Replace/flag the report bibliography problem in KNOWN_ISSUES (list which entries are unrelated), and draft correct reference entries only for papers named in the final-review slides (do not invent DOIs or details).
```
