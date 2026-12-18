# Phase J (spec 18 expo cut: spec 15 + needed part of spec 16): interim report, 18 Dec 2026 05:10 IST

Branch `expo-ux-v1` in worktree `../orbis-expo` (from `expo-safe` = 319f8fb, tag pushed). NOTHING COMMITTED YET (waiting for Faiz's OK).
Demo folder, ports 8000/8100 and the tunnels were not touched. Test ports used: 8001, 8101, 5174, 8012-8017, 8117, 5184-5186, 8391.

## Done (with evidence from real runs)
- Profile contract (`profile` on POST /api/plan; shared/types.ts, schemas, TripRequest): golden test vs expo-safe passes (tests/backend/test_profile_golden.py).
- Interest weights (100 filter, quota pool, fill-ins weighted by share), pace profiles, crowd policy, members, 1-3 day windows, step-free, reasons (scheduling/reasons.py), interests catalogue (py = ts, test), set_stay / set_arrival with nearest-time fix, GET /api/regions, paged GET /api/pois, GET /api/plan/pace-profiles: tests/backend/test_profile.py (26 tests) pass.
- Pace calibration (scripts/simulate_trips.py --calibrate-pace, data/pace_calibration.json): fast 6.29 stops/day, 46.5 min stay; moderate 4.43, 62.4; relaxed 3.00, 85.2. Ordering test passes.
- Data: the 5 configured regions (pipeline, also upserted to fetched_pois) and all 14 districts (scripts/ingest_districts.py, admin-boundary areas, resumable, data/raw git-ignored, files only): every district "ready" (347 Wayanad to 2,716 Ernakulam places; worship sites dominate everywhere; opening hours on <3 %).
- Planning time: 3-day trip in Ernakulam 8.5 s, Thrissur 9.8 s, Kochi 6.1 s (straight-line travel; was 145 s before fixing the signal-store re-read and quadratic shortlist dedupe).
- Screens: Launch, 6-step wizard (drafts, Back keeps values, Close saves draft), editable preview with Why chips and edits, Proceed, mini-map (drag, corner menu, expand), full-screen map, dock 56 px with 3 s auto-hide + grab pill + scroll hide, accordion details, design.md updated, docs/API_V2.md section 7e.
- Bugs found and fixed on the way: "24:00" hours crashed planning (pre-existing), sheet handle tap did nothing (pre-existing), non-Munnar trips started from Munnar town.
- Tests run: unit 83/83; backend folders (earlier run) 187 + 518 + 71 + 22 + 42 + 211 + 31 + 18 passed, 1 failure pre-existing on expo-safe (test_places_v3 daily cap); after later changes recommender+signals 242/242, profile+scheduler 215/215. e2e: shell 13/13, screens-mock 36/36, flow-mock 1/1, expo-flow 8/8 mock + 2/2 live (8001), expo-a11y 2/2 (axe, light and dark, 0 serious/critical), sim-panel 4/4, expo-sim-scenarios 5/5 (E6), flow-backend 2/3 (My trips count, being checked). Bundle: Launch loads no map/wizard chunk (test); index 403.7 kB -> 385.0 kB.

## Cut (spec 18 section 4) or partial
- Multi-district day blocks: cut, one district per trip, the Where step says so.
- Draft/commit API, DB serving, per-age prices, pets, festivals: out (as spec 18).
- Partial: Creating screen progress is time-based (no API progress); accordion has no photo or crowd-by-hour chart; dock auto-hide applies to the full-screen map (navigation keeps hiding the dock as before); landslide scenario uses the simulator id top_station, so it proposes on no real plan (pre-existing).

## Late fixes and results (06:00-07:00)
- places-v3 4/4, pwa 7/8 (the push-notification step fails: it uses the browser's service-worker debugging hooks, which nothing here changed; not verified on expo-safe), nav-sim 6/6, flow-sim 2/2 (proposal 10 s after the rain), flow-backend 3/3.
- Fixed: the More screen crashed once a learning run had happened (`last_run` is the run record, the screen expected a string; pre-existing). The mode warning (simulator not reachable) now shows on the Launch page too.
- Risk: with stops one minute apart (fast pace), the "ask" stop mode skipped one stop in nav-sim.
- prod-check skipped (needs a build pointing at port 8000; not run, to keep away from the demo).
- Runbook: docs/webapp/EXPO_RUNBOOK.md.

## Left to do
- Real-phone check; commit + push after Faiz's OK; merge into the demo folder after the rehearsal.
- Not verified: real phones, live Overpass/Google, road-routing (OSRM) timing for big districts, prod-check, the pwa push step.
