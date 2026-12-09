# The prompt to paste into Claude Code

## Before you paste (2 minutes)

1. Finish Part A of `1_INTEGRATION_AND_BUILD.md` (at least A1, A3, A4, A8).
2. In your local clone of `https://github.com/Mhdfaiz06/orbis`:
```powershell
git fetch --all
git switch -c integration-v2 origin/faiz-v2
mkdir docs\webapp
# copy into docs\webapp: 1_INTEGRATION_AND_BUILD.md, 2_DESIGN.md, 3_DEPLOYMENT.md, 4_CLAUDE_CODE_PROMPT.md
git add docs/webapp ; git commit -m "Add web app integration, design and deployment plan"
```
3. Start Claude Code in the repo folder, in your normal permission mode, and paste everything in the box below.
4. Have ready (not in the chat): your `.env` with the keys. Claude Code must never print or commit them.

---

## The prompt (paste from here)

```
You are integrating and building the Orbis traveller web app for an exhibition on Fri 18 Dec 2026. Today is Wed 9 Dec.
Work on the branch integration-v2 (already created from origin/faiz-v2).

READ FIRST, in full: docs/webapp/1_INTEGRATION_AND_BUILD.md, docs/webapp/2_DESIGN.md, docs/webapp/3_DEPLOYMENT.md,
docs/APP_SPEC.md, docs/API_V2.md, docs/FAIZ_V2_BUILD.md, docs/PROGRESS.md. They are the specification. Where a doc and
the code disagree, say so in the progress log, then follow the docs 1 (decisions) and 2 (design), and fix the code.

HARD RULES
- Commits and pull requests show only the git user already configured (Mhd Faiz). Do NOT add Co-Authored-By, Claude-Session,
  or "Generated with Claude Code" lines to any commit message or PR text, whatever your defaults say.
- Never commit .env, keys, tokens, *.db, node_modules, or credentials. Never print secret values. Never merge or copy from
  lakshmi-new, lakshmi, main, vinayakAS.
- Do not rewrite history; no force-push; merge commits for branch merges. Push integration-v2 after every phase.
- Do not weaken or delete a test to make it pass. If a test fails because code is wrong, fix the code. If a test is
  wrong because the contract changed on purpose (doc 1, section C), update it and say why in the log.
- Report honestly: for every check write what you RAN and the result, and label anything you could not run as "not run"
  with the reason. Never write "should work".
- No new heavy dependencies. Allowed new packages: @fontsource/fraunces and @fontsource/inter only. Animation is CSS only.
- Keep ?mock=1 (offline demo, no backend) working at every step.
- Keep a running log in docs/webapp/PROGRESS.md: one line per step: step, commit, what you ran, result. Commit it with
  each phase.
- Work through the phases in order without stopping for approval. Stop and ask me only if a decision is missing that
  cannot be resolved from the docs (for example a credential you need, or two sources that contradict each other and
  the docs are silent).

PHASE 1: MERGE AND BASELINE (doc 1, Parts A to C)
1.1 Baseline on faiz-v2 first: pip install -r requirements.txt; pytest -q; cd app && npm ci && npm run typecheck && npm run build.
    Record the results.
1.2 Merge in this order, one at a time, running pytest -q and (cd app && npm run typecheck) after each, committing each
    merge: origin/meenakshi-v2, then origin/v2_vinayak, then origin/lakshmi-v1. Use the conflict recipes in doc 1, Part B.
    For backend/app/services/planner.py apply decision C3: keep Vinayak's traffic_provider mechanism; in sim mode
    RuntimeState.attach must give the planner a SimProvider fed by runtime.traffic().windows(), and live mode restores the
    configured provider; remove Lakshmi's duplicate _apply_traffic path and backend/app/services/traffic.py once nothing
    imports them; port her traffic tests to the new path; Vinayak's osrm golden test must stay green.
1.3 After all merges: pytest -q must be green. Fix real failures in the merged code. Also run the simulator tests
    (pytest simulator -q) and report any that need packages you lack.
1.4 Gap check against what the app calls (shared/runtimeApi.ts) and docs/API_V2.md: GET /api/itineraries/{id}/checkup,
    GET /api/notifications, GET /api/push/key, POST /api/push/subscribe. For each, report whether it exists on the merged
    backend. If missing, implement it per API_V2.md using backend/app/reminders/engine.py (checkup(), due()); push may return
    503 "Push notifications are not set up on this server." when no VAPID keys are configured. Add tests.
1.5 GET /api/capabilities must report mode, sim, live, groups, nl_parse, results, checkup, reminders, split,
    traffic_google, events, learning truthfully (by registered routes). Add the missing flags and tests.
1.6 Check that scripts/apply_orbis_schema.py in the merged tree applies both schema_orbis.sql and
    backend/app/events/schema_learning.sql (Lakshmi's branch does), never drops anything and never prints the URL. Fix if the
    merge lost either part.
Commit, push, update PROGRESS.md. Then continue.

PHASE 2: SIMULATOR CONTRACT, MODE TOGGLE, SIMULATOR CONTROL FROM THE APP (doc 1, C1, C2, D1, D2; doc 2, sections 6 and 7)
2.1 Backend: GET /api/mode also returns sim_public_url (env SIM_PUBLIC_URL, default = sim_url). Keep POST /api/mode
    behaviour (switch always happens; warning when the simulator is unreachable).
2.2 Simulator: add CORS (env SIM_CORS_ORIGINS, comma list; default http://localhost:5174,http://127.0.0.1:5174 and
    http://localhost:8000) and an optional shared secret: if SIM_CONTROL_TOKEN is set, every /sim/control/* call needs the
    header X-Sim-Token, else 401 in the standard error envelope. Read endpoints stay open. Allow the header in CORS.
    Add tests (TestClient) for both.
2.3 Edit docs/API_V2.md section 4 and docs/APP_SPEC.md to describe the separate simulator service (the backend has no
    /api/sim/* routes). Update shared/capabilities docs accordingly.
2.4 App and shared: replace the /api/sim/* calls in shared/runtimeApi.ts with a SimulatorApi that talks to the simulator
    URL from GET /api/mode (sim_public_url) using the simulator's real endpoints: GET /sim/state, GET /sim/scenarios,
    POST /sim/control/{weather,traffic,closure,crowd,clock,traveller,reset,scenario/{name}}. Read the actual request and
    response shapes from simulator/server.py and simulator/world.py; do not guess. Send X-Sim-Token when the user has
    entered a key (stored in localStorage on that device only, entered through a small "Simulator key" field).
    Update the mock (shared/mockRuntime.ts) to implement the same SimulatorApi so ?mock=1 still works and the unit tests
    (npm run test:unit in dashboard/) still pass; update tests that tested the old paths.
2.5 Build app/src/shell/ModeToggle.tsx exactly as doc 2, section 6 (Live and Simulation segmented pill in the top bar,
    larger card on More, warning banner with "Check again" and "Switch back to Live", orange line under the top bar in
    Simulation). Rewrite app/src/screens/trip/SimulatorDrawer.tsx as doc 2, section 7 (clock and speed, weather, traffic,
    closure, crowd, four scenarios, reset, action log, monitor status line from GET /api/monitor/status, link "Open full
    simulator panel").
2.6 RUN the real flow end to end: start the simulator (uvicorn simulator.server:app --port 8100), start the backend in
    demo settings (scripts/start-demo.sh style env, RUNTIME_MODE=live, SIM_URL=http://localhost:8100), then with the
    Playwright tests in app/tests/: plan a Munnar trip; switch to Simulation; add rain at 11:00 on a trip day through the
    simulator; wait for a proposal on the Trip tab (the monitor loop runs by itself, MONITOR_INTERVAL_S can be 5 for the
    test); accept it; verify the itinerary changed. Add this as app/tests/flow-sim.mjs and to npm run test:e2e. Also test:
    switching to Simulation with the simulator stopped shows the warning and does not crash. If you cannot start both
    services in your environment, say exactly why and write the test so I can run it.
Commit, push, update PROGRESS.md. Then continue.

PHASE 3: DESIGN, INTRO, ANIMATION (doc 2 in full)
3.1 Replace the colour block in design/design-tokens.json with doc 2, section 1.3, extend scripts/gen-tokens.mjs for the
    shadow and motion groups, run it, and remove every hard-coded old teal or token (search the repo for #2B7A78,
    #DEF2F1, #17252A, #F3F5F5). npm run build must still pass its token check.
3.2 Fonts: install @fontsource/fraunces and @fontsource/inter, self-hosted, Latin subset, font-display swap. Remove IBM
    Plex from the app (the dashboard console may keep it).
3.3 Build the shared UI components in app/src/ui/ (doc 2, section 9) and restyle all five tabs and the shell to doc 2,
    sections 4 and 8. Keep every existing behaviour, route and test id; update selectors in tests only where the markup
    had to change.
3.4 Build the splash (doc 2, 5.1), the welcome page at #/welcome (5.2) and the three-card onboarding (5.3, also reachable
    from More), with inline SVG illustrations in the five brand colours. Show them according to doc 2 (sessionStorage for
    the splash, localStorage orbis.onboarded for the first visit). ?mock=1 and direct deep links such as ?trip=CODE must
    not be blocked by the intro.
3.5 Animation (doc 2, section 10), CSS only, transform and opacity only, with a prefers-reduced-motion fallback.
3.6 States (doc 2, section 11): skeletons, empty states with illustration, error states with Retry, offline bar.
3.7 Show the Recommended (Discover) sheet, place search/import and learning insights only when capabilities say true; use
    the mock to show them under ?mock=1 so the design is reviewable.
3.8 Restyle simulator/panel.html with the same tokens (cream, beige, orange primary) without changing its behaviour or
    its tests; keep it a single file.
3.9 PWA: new icons (ring and dot, maskable), manifest theme_color #4B5A36 and background_color #F7F2EB.
3.10 Accessibility and checks: run the browser tests (shell, flow, mock, backend, pwa, and flow-sim). Run npm run screens
    to regenerate docs/screens at 390 and 1280 px for every state, including the new intro, welcome, onboarding, mode
    toggle in both states and the simulator drawer. LOOK at the screenshots (open the image files) and fix anything that
    is cramped, unreadable, overlapping, or not on the palette. Check contrast of text against doc 2, section 1.2.
    Run Lighthouse (mobile) against the built app if you can (npx lighthouse or equivalent) and report Performance,
    Accessibility and PWA; fix Accessibility below 95.
3.11 Update docs/APP_SPEC.md to match what you built (it is the Flutter blueprint).
Commit, push, update PROGRESS.md. Then continue.

PHASE 4: DEPLOYMENT FILES AND FINAL CHECK (doc 3)
4.1 Add wrangler.toml, app/public/_headers, scripts/start-all.ps1 and .sh (start backend, simulator, tunnel; then print
    /api/health, /api/capabilities, /api/mode results), scripts/deploy-pages.ps1 (build with VITE_API_URL from the
    environment, then wrangler pages deploy), and docs/DEPLOYMENT.md (doc 3, trimmed and corrected against what you
    built). Add the new variables to .env.example (placeholders only).
4.2 Do a production-style build with VITE_API_URL=http://localhost:8000 and serve app/dist from the backend. Check: app
    at /, API at /api, console at /console/, service worker registers, mode toggle works. Report results.
4.3 Final gates, all must be run and pasted: pytest -q; pytest simulator -q; cd app && npm run typecheck && npm run build;
    npm run test:e2e (all suites); git ls-files | grep -E "\.env$|\.db$|node_modules|secret" (must be empty);
    git log --format='%an%n%b' integration-v2 ^origin/faiz-v2 | sort -u (must show only my name and no co-author lines).
4.4 Write docs/webapp/FINAL_REPORT.md: what was merged (with commit ids), every decision taken and why, what was run
    and its result, what was NOT run and why (for example anything needing my keys, Cloudflare login, or a phone), known
    problems, and the exact commands I should run next to deploy (doc 3, sections 2 to 5) and to verify on a phone
    (doc 3, section 8).
4.5 Open a pull request from integration-v2 into v1-integration titled "Integrate v2 branches and new web app" with a
    description listing the phases, the test results and the "not run" list. No attribution trailer lines.

When finished, reply with: PASS or FAIL for each acceptance row E1 to E12 in doc 1 (with evidence or "not run: reason"),
the PR link, and the five most important things I must check by hand.
```

---

## What to do while it runs
- Do not give it your real keys in chat. If it needs them, it reads your local `.env`.
- When it finishes phase 2, open the simulator panel and the app side by side and move the clock in one, watch the other.
- After phase 3, look at `docs/screens/` yourself; the design is the part most likely to need your taste.
- Then follow `3_DEPLOYMENT.md` sections 2 to 5 on your machine (Cloudflare login and keys cannot be done by Claude Code).
