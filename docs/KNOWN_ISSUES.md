# KNOWN_ISSUES.md

| # | Issue | Impact | Fix |
|---|---|---|---|
| 1 | Fetch engine live paths (Overpass, Wikidata, Gemini categoriser, Postgres) never run against real services | Possible query/class-ID bugs | Run Munnar once with internet; fix; add recorded fixtures |
| 2 | `.github/copilot-instructions.md` and `AGENTS.md` say "nothing implemented" | Misleads AI assistants | Replace with pointers to `CLAUDE.md` |
| 3 | Folder `Trip planner llm/` has spaces; tests use flat imports; no requirements/.env.example | Hard to import/deploy | Rename to `recommender/`, add package + requirements |
| 4 | Scheduler has no HTTP API; `backend/app/main.py` is hello-world | Cannot demo | Phase 1 tasks |
| 5 | Agentic monitor (n8n+LangGraph) not in repo; earlier prototype used a dummy replanner | No automatic replan | Phase 3 |
| 6 | Scheduler tests need `pytest` (not in minimal env) | `unittest discover` shows import errors | `pip install -r requirements.txt` |
| 7 | `entry_cost`, durations, indoor flags and opening hours are defaults, not real data | Plans less realistic | Overrides file for demo; real data in Phase 4 |
| 8 | Travel times are Haversine, not road distance (Munnar is hilly) | Optimistic timings | Road factor or OSRM |
| 9 | Category vocabulary differs (Orbis 10 vs recommender vocab vs scheduler `POIType`) | Mapping bugs | Single mapping table in `docs/API_CONTRACTS.md` + code; test it |
| 10 | Two LLM providers appeared in designs (Claude vs Gemini) | Confusion | Gemini only (decided) |
| 11 | In-memory conflation, not PostGIS | Scale/consistency | Phase 4 |
| 12 | Report bibliography contains unrelated (diabetic-retinopathy) references | Academic risk | Replace before final submission |
| 13 | `poi_key` (upsert key) can change if a merge result changes between runs | Duplicate rows | Re-key on master merge or run dedup in SQL |
| 14 | Python version: pyproject says >=3.9; code tested on 3.13 only | Compat | Set to >=3.11 or test 3.9 |
