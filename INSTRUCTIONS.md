# INSTRUCTIONS.md — How to work on Orbis

Audience: any teammate or AI assistant. Goal right now: **a working end-to-end demo, then polish.**

## 1. Setup (once)
```bash
git clone https://github.com/Mhdfaiz06/Orbis && cd Orbis
git checkout main && git pull
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                    # add GEMINI_API_KEY; DATABASE_URL optional for demo
pytest tests/ -q                                        # sanity check: should be green
```

## 2. Git workflow
- `main` is protected by convention: **branch → PR → review → merge**. Branch names: `feature/<area>-<what>`, `fix/<what>`.
- One module per branch to avoid conflicts (fetch / recommender / scheduler / api / app / dashboard).
- Small commits, imperative messages ("Add /plan endpoint"). Never commit `.env`, caches, or generated `data/*_pois.json`.
- Before opening a PR: tests pass, no secrets, docs updated if a contract changed.

## 3. Definition of done (every task)
1. Code in the right module boundary; typed; errors raised, not swallowed.
2. Offline test added (fixtures/mocks; no live network).
3. `docs/API_CONTRACTS.md` updated if any JSON shape changed.
4. Runs from the commands in `CLAUDE.md`; README updated if a command changed.
5. The `docs/TASKS.md` checkbox ticked, with a one-line note of what was and wasn't verified.

## 4. Engineering rules (short version)
- LLM = ranking/explaining only. Validate output against input ids + schema. Temperature ≤ 0.2.
- Deterministic code owns geometry, time, money, feasibility.
- Config via env vars; fail loudly with a clear message.
- Cache external calls (`.fetch_cache/`) so the demo works offline.
- Log with `logging`, not `print`, inside libraries. Return structured traces (see `docs/MONITORING.md`) at each pipeline stage.

## 5. Build order for the prototype (follow in sequence)
1. **Merge fetch engine** (`feature/fetch-engine`) → run Munnar once with internet to fill the cache → commit nothing generated.
2. **Wire data → recommender**: feed `data/munnar_pois.json` + a preference JSON to `POST /recommend`; confirm valid output.
3. **Adapter** `backend/app/services/pipeline.py`: recommender output + POI data → scheduler `POI`/`TripRequest` (map categories → `POIType`, add `opening_windows`, `preference_score` = recommendation_score).
4. **Scheduler API**: `POST /api/plan` (preferences → itinerary) and `POST /api/replan` (itinerary + disruption → new itinerary) in `backend/app/api/`.
5. **Weather**: Open-Meteo forecast fetch + a manual "simulate rain" switch for the demo.
6. **Trace emitter**: every stage posts `{trace_id, stage, input, output, duration_ms, status}` to `/trace` (see MONITORING).
7. **Flutter app** (3 screens): preferences → itinerary (map + timeline) → disruption banner with Accept/Decline replan.
8. **Dashboard**: live trace flow + map of the itinerary before/after replan.
9. **Rehearse** the demo script in `docs/DEMO_PLAN.md`, including the offline fallback.

## 6. Demo-safety checklist
- [ ] Munnar data cached; `--offline` run works with Wi-Fi off.
- [x] `RECOMMENDER_MODE=canned` works if Gemini is down (`scripts/demo_backend.sh`).
- [x] "Simulate rain" (`POST /api/simulate/rain`) works without a weather API.
- [ ] One command starts everything (`docs/DEMO_PLAN.md` §Run).
- [ ] Backup screen recording of a full run.

## 7. When stuck
Check `docs/KNOWN_ISSUES.md`, then the contract in `docs/API_CONTRACTS.md`. If a contract is wrong, fix the doc and the code together in one PR.
