# KNOWN_ISSUES.md

| # | Issue | Impact | Fix |
|---|---|---|---|
| 1 | Fetch engine live paths (Overpass, Wikidata, Gemini categoriser, Postgres) never run against real services. 2026-10-20 attempt: overpass-api.de HTTP 502, kumi mirror timeouts | Possible query/class-ID bugs; demo uses the 14-place sample | 2026-10-21: cause found - the shared overpass-api.de name round-robins to an overloaded backend (z); `lz4.` answered. Default `OVERPASS_URLS` now lists lz4/z directly; add recorded fixtures |
| 2 | `.github/copilot-instructions.md` and `AGENTS.md` say "nothing implemented" | Misleads AI assistants | Replace with pointers to `CLAUDE.md` |
| 3 | ~~Folder `Trip planner llm/` has spaces~~ | — | **Fixed**: `recommender/` package, tests in `tests/recommender/`, root requirements/.env.example |
| 4 | ~~Scheduler has no HTTP API~~ | — | **Fixed**: `/api/plan`, `/api/replan`, `/api/simulate/rain` (API_CONTRACTS §4) |
| 5 | Agentic monitor (n8n+LangGraph) not in repo; earlier prototype used a dummy replanner | No automatic replan | Phase 3 |
| 6 | Scheduler tests need `pytest` | `unittest discover` shows import errors | `pip install -r requirements.txt` (old numpy/pandas pins required Py ≥3.12; removed — unused) |
| 7 | `entry_cost`, durations, indoor flags and opening hours are defaults, not real data; `data/overrides/munnar.json` values are all estimates | Plans less realistic | Verify overrides, add source URLs; real data in Phase 4 |
| 8 | ~~Travel times are Haversine, not road distance~~ | — | **Fixed**: OSRM `/table` matrix + disk cache; Haversine x1.4 only as a labelled fallback. Public OSRM server is rate-limited: warm the cache before demos |
| 9 | Category vocabulary differs (Orbis 10 vs recommender vocab vs scheduler `POIType`) | Mapping bugs | Single mapping table in `docs/API_CONTRACTS.md` + code; test it |
| 10 | Two LLM providers appeared in designs (Claude vs Gemini) | Confusion | Gemini only (decided) |
| 11 | In-memory conflation, not PostGIS | Scale/consistency | Phase 4 |
| 12 | Report bibliography contains unrelated (diabetic-retinopathy) references | Academic risk | Replace before final submission |
| 13 | `poi_key` (upsert key) can change if a merge result changes between runs | Duplicate rows | Re-key on master merge or run dedup in SQL |
| 14 | ~~Python version~~ | — | pyproject now `>=3.11`; full suite run on 3.11.9 |
| 15 | Scheduler enforces the budget per daily route, not per trip | Multi-day trips could exceed the budget | Adapter passes budget/number_of_days per day; backend re-checks the trip total |
| 16 | `validate_route` checks `request.must_visit` on every day | Multi-day plans always "infeasible" if must_visit is set | Adapter leaves `must_visit=[]` and flags `POI.is_mandatory`; backend checks must-visits trip-wide |
| 17 | Costs ignore `group_size` (entry_cost is per person) | Budget check optimistic for groups | Multiply in scheduler or adapter once prices are real |
| 18 | `accessibility_required=true` rejects every POI (no `wheelchair_accessible` data) | Empty plan | Add accessibility data/overrides before exposing the toggle |
| 19 | Replan weather applies to the whole rest of the day (so outdoor stops after the rain window are also replaced, 2026-10-21; before, they were kept, blocked every repair and could be re-timed into the rain); `delay` drops overlapping visits instead of shifting the day | Coarser than real conditions | Time-windowed weather in the scheduler; real delay model |
| 20 | (Mitigated: indoor rain reserve in the shortlist.) Replacements come only from recommended POIs; with the sample data there is no spare indoor place, so rain only removes stops | Weak rain demo | Use fetched data; optionally keep a rain-reserve of indoor POIs in /api/plan |
| 21 | `replan_trip` used the trip start date for day N (fixed in this change) and mutates `current_itinerary.trip_request.weather_condition` | Wrong dates / side effects for direct callers | Date fixed; backend passes copies. Remove the mutation in the scheduler |
| 22 | Itineraries and traces are in memory | Lost on restart | Postgres repository (interface ready) |
| 23 | Supabase already has a hand-designed `pois` table (districts, climate, opening hours; 0 rows) that does not match the fetch engine | `--db` would fail on the old table name | Fetch engine writes `fetched_pois` instead; decide later whether to migrate into `pois` |
| 25 | (Mitigated by cluster-first days, 2026-10-21.) Munnar roads are hub-and-spoke with far headline places (Top Station 64 min, Kanthalloor 85 min, Meesapulimala 74 min from town), so 3 compact groups are not always possible: one demo day still has 44% travel, and some days end early because places more than 40 min from every day are dropped | Long-drive or short days | Tune `clustering.MAX_DETOUR_MINUTES`; multi-day ALNS objective (rewrite) |
| 24 | Supabase direct host is IPv6-only; campus/home networks without IPv6 cannot resolve it | `DATABASE_URL` connect fails | Use the Session pooler URL (port 5432; the 6543 transaction pooler breaks psycopg prepared statements) |
| 26 | ~~The live Gemini call had no client timeout~~ (one reply took 128 s on 2026-10-21) | — | **Fixed**: `RECOMMENDER_TIMEOUT_S`=45 with SDK retries off; with `RECOMMENDER_FALLBACK=canned` a slow reply gives a labelled `canned_fallback` plan |
| 27 | Day 1 (`--teal-dark`) and day 3 (`--teal`) routes are similar hues on the map | Harder to tell days apart in "All days" | Numbers and tabs disambiguate; consider a dash pattern per day if users confuse them |
| 28 | `docs/*.md` (including the new `docs/DESIGN.md`) match the `*.md` rule in `.gitignore` | DESIGN.md will not reach teammates via git | Add `!docs/DESIGN.md` (or untrack policy decision) |
