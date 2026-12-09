# Orbis web app: integration and build plan

Read this first. Files in this set: `1_INTEGRATION_AND_BUILD.md` (this), `2_DESIGN.md`, `3_DEPLOYMENT.md`, `4_CLAUDE_CODE_PROMPT.md`.
Today is Wed 9 Dec 2026. Decision gate Sat 12 Dec (also Flutter go/no-go). Integration freeze Mon 14 Dec. Exhibition Fri 18 Dec.

---

## Part A. Do these BEFORE you paste the prompt

Order matters. Items marked **blocker** will make the integration wrong or insecure if skipped.

| # | Do | Why | Blocker |
|---|---|---|---|
| A1 | Ask Lakshmi, Vinayak and Meenakshi to push their final work today and tell you the branch name. Current heads: `lakshmi-v1` (aef3ee2, 8 Dec), `v2_vinayak` (6a026cd, 8 Dec), `meenakshi-v2` (3f50ae6, 8 Dec). | Integration builds on a moment in time. Anything pushed later is a second merge. | yes |
| A2 | Give Vinayak and Meenakshi their checklists (`VINAYAK_CHECKLIST.md`, `MEENAKSHI_CHECKLIST.md`) and ask for the filled results before you merge. | The merge assumes their features work. | no, but saves a day |
| A3 | **Revoke the leaked Google OAuth client secret** that is in the history of `lakshmi-new` (Google Cloud Console, APIs and Services, Credentials). Never merge or copy from `lakshmi-new`. | A secret in git history is public to anyone with repo access. | yes |
| A4 | Decide the traffic mechanism (see C3). Recommended: keep **Vinayak's provider**, feed it from the simulator. | Lakshmi and Vinayak each built traffic-in-planning. Both cannot stay. | yes |
| A5 | Gather keys in a local `.env` (never commit): `GEMINI_API_KEY`, `GOOGLE_MAPS_API_KEY` (Places and Routes, billing enabled), Supabase `DATABASE_URL` (session pooler string), `MONITOR_TOKEN` (long random), VAPID keys if you want push. | Live mode needs them. Offline demo mode works without. | no |
| A6 | Choose the public names: domain on Cloudflare, e.g. `orbis.<yourdomain>` (app), `api.<yourdomain>` (backend), `sim.<yourdomain>` (simulator panel). | Needed for CORS and the deployment file. | no |
| A7 | Tell Meenakshi the v3 items (place signals, gem score, `GET /api/discover`, place search and import) are **not on any branch yet**. The web app will show the Recommended popup only when the server reports `discover: true`, so it degrades cleanly. | Avoids a half-built screen. | no |
| A8 | In your local clone create `docs/webapp/` and copy these four files into it, plus `docs/FAIZ_V2_BUILD.md` and `docs/API_V2.md` if they are not already there. Do this **before** starting Claude Code (it cannot see your Downloads folder). | Claude Code reads them from the repo. | yes |

### What I found when I checked the branches (9 Dec)

- `faiz-v2` already contains a working traveller web app in `app/` (React 18, Vite, TypeScript, PWA, five tabs: Plan, Itinerary, Trip, Group, More), a `shared/` API client with an offline mock mode (`?mock=1`), a mode chip, a simulator drawer, a screen spec (`docs/APP_SPEC.md`), design tokens (`design/design-tokens.json`), a console in `dashboard/`, and the backend serves both (`/` and `/console/`). It was built **mock-only**: its simulator talks to `/api/sim/*` routes that the real backend does not have.
- Lakshmi's `lakshmi-v1` has the simulator as a **separate service** (`simulator/`, port 8100, own panel at `/`), the `backend/app/runtime/` ports and mode switch (`GET/POST /api/mode`), the always-on monitor loop with `/api/monitor/status`, the decision score, events and learning endpoints, and reminders. She already removed the committed `node_modules` (commit T0).
- `v2_vinayak` has traffic wired into planning, `/position` and `/live`, leg learning, the split route and the route bonus.
- `meenakshi-v2` has the group merge, `POST /api/nl/parse`, `GET /api/results`, data checks, recorded replies and the MCP server.
- **Trial merge, in a scratch copy, in this order:** `faiz-v2` + `meenakshi-v2` merged cleanly. Adding `v2_vinayak` conflicted in three files (`backend/app/api/routes.py`, `backend/app/capabilities.py`, `backend/app/main.py`), all trivial (imports and a comment). Adding `lakshmi-v1` conflicted in three more (`.env.example`, `backend/app/main.py`, `backend/app/services/planner.py`); the first two are trivial, **`planner.py` is a real design conflict** (two traffic mechanisms, C3).
- **Not done by me:** I did not run the test suite on the merged result (my sandbox has no FastAPI), and did not look at how the browser app behaves. The prompt makes Claude Code do both.
- **Possible backend gaps for the app** (my search found only `POST /api/reminders/dispatch`): `GET /api/itineraries/{id}/checkup`, `GET /api/notifications`, `GET /api/push/key`, `POST /api/push/subscribe`. The app calls them. If they are missing, the app must hide those cards (they are behind capability flags) or the backend must add them. Phase 1 of the prompt checks this.
- Not on any branch: the v3 Meenakshi features (signals, gem score, discover, search, import, insights) and Vinayak's `evaluation/` harness.

---

## Part B. Merge order and branch

Create `integration-v2` from `origin/faiz-v2` (it has the app and `shared/`). Merge in this order, one at a time, run `pytest -q` and `cd app && npm run typecheck` after each:

1. `origin/meenakshi-v2`: clean.
2. `origin/v2_vinayak`: three small conflicts (below).
3. `origin/lakshmi-v1`: three conflicts (below).

Rules: merge commits (no rebase), no force-push, commits show only Faiz as author with no co-author or "generated by" lines. Never merge `lakshmi-new`, `lakshmi`, `main`, or `vinayakAS`.

### Conflict recipes

| File | Merge | Resolution |
|---|---|---|
| `backend/app/api/routes.py` | v2_vinayak | Keep both import blocks. Keep `os`, `Path`, `REPO_ROOT`, `gemini_nl`, `parse_preferences` (from faiz-v2 side) and `datetime`, `LiveService`, `LiveSimConflictError` (Vinayak). One `from datetime import date, datetime, timedelta`. |
| `backend/app/capabilities.py` | v2_vinayak | Both sides created the file. Keep the faiz-v2 version (it has the router and `FEATURE_PATHS`). Then add Vinayak's features if his version lists any the faiz-v2 one lacks (`live`, `split`). |
| `backend/app/main.py` | v2_vinayak | Keep both: `static_serving` imports and `make_provider`. |
| `.env.example` | lakshmi-v1 | Keep both blocks: faiz-v2's "Real use" block, Lakshmi's runtime block (`RUNTIME_MODE`, `SIM_URL`, `SIM_TIMEOUT_S`, `MONITOR_AUTORUN`, `MONITOR_INTERVAL_S`). Remove the duplicate `TRAFFIC_PROVIDER`/`GOOGLE_MAPS_API_KEY` lines (python-dotenv keeps the first value of a repeated key). |
| `backend/app/main.py` | lakshmi-v1 | Union of imports (capabilities, live, monitor config and `run_check` from faiz side; events, learning, reminders, `MonitorLoop`, `RuntimeState` from Lakshmi). In `create_app()` keep **both** the `LiveService(...)` block and Lakshmi's runtime block, and make sure the router list includes capabilities, runtime, events, learning and reminders routers. Keep `lifespan` that starts and stops the monitor loop. |
| `backend/app/services/planner.py` | lakshmi-v1 | See C3. |

---

## Part C. The decisions the prompt will follow

### C1. One contract change: the simulator is a separate service

The faiz-v2 app and `docs/API_V2.md` section 4 assume `/api/sim/clock`, `/api/sim/events`, `/api/sim/scenarios...` on the backend. In the new design the backend has **no** simulator routes. It has only `GET/POST /api/mode`. The simulator is its own program with its own web panel and API (`/sim/state`, `/sim/control/*`).

Changes:
- App: replace the simulator client in `shared/runtimeApi.ts` with a `SimulatorApi` that talks to the **simulator URL** (`/sim/...`). The URL comes from `GET /api/mode` (field `sim_url`; add `sim_public_url` for the browser, because the backend's `SIM_URL` may be an internal address).
- Simulator: add CORS (`SIM_CORS_ORIGINS`, default the app origins). Add an optional shared-secret header for control calls (`SIM_CONTROL_TOKEN`) so an exposed panel cannot be driven by strangers.
- Contract: edit `docs/API_V2.md` section 4 to say what is above. The three capability flags `mode` and `sim` stay; `sim` now means "the simulator service answered".
- The app also keeps a link "Open full simulator panel" that opens the simulator's own page in a new tab.

### C2. Mode toggle (Live and Simulation)

A single, always visible control in the top bar (and a larger version on More). Behaviour:
1. Shows the current mode from `GET /api/mode`.
2. Switching calls `POST /api/mode {"mode": "sim" | "live"}`.
3. Switching to Simulation when the simulator is unreachable still switches (the backend says so in `warning`); the app shows the warning in plain words and a "Check again" button. It never silently stays in the old mode.
4. In Simulation the whole app wears a visible state: orange "Simulation" pill, a thin orange line under the top bar, and the Trip tab shows the simulated clock. Live shows a sage "Live" pill.
5. Live mode uses the phone's GPS (Share my location). Simulation mode takes position from the simulator's traveller.

### C3. Traffic: one mechanism, not two

Vinayak: `TRAFFIC_PROVIDER` (`osrm`, `sim`, `google`, `learned`) built once in `create_app()` and injected into `PlannerService`; legs get `minutes`, `base_minutes`, `traffic_factor`, `traffic_samples`; golden test proves `osrm` leaves plans unchanged.
Lakshmi: `planner.traffic` source set by `RuntimeState.attach`, `_apply_traffic`, `read_windows`, `retime_with_traffic` in `backend/app/services/traffic.py`.

**Recommended:** keep Vinayak's. In the merged planner keep his `traffic_provider` constructor argument and `_apply_traffic_to_plan`. In sim mode, `RuntimeState.attach` must give the planner a `SimProvider` whose windows come from the simulator (`runtime.traffic().windows()`), and switch back to the configured provider in live mode. Delete Lakshmi's `_apply_traffic`, `self.traffic` and `services/traffic.py` once nothing imports them, and port her traffic test to the new path. Keep Vinayak's golden test green.
Alternative (not recommended): keep Lakshmi's and drop Vinayak's, but then his tests, `learned` provider and `Positions` work need rework.

### C4. What the web app is, in one paragraph

A phone-first, installable web app for travellers (the old `dashboard/` stays as the operator console). It opens with a short branded intro, then five tabs. Plan: describe the trip in words or fill a form. Itinerary: the day-by-day plan with a map, edits and history. Trip: what is happening now, suggested changes with Accept/Decline, and the simulator when in Simulation mode. Group: join codes, merged preferences, split and meet. More: My trips, install, permissions, the mode toggle, Insights, server facts. A "Recommended" popup (Discover) appears when the server has it. The app must work with no backend (`?mock=1`), with the backend in Live mode, and with the backend plus simulator.

---

## Part D. Build scope (what Claude Code must deliver)

Ordered by importance. Everything in the first three groups is **required** for 18 Dec.

### D1. Make it work (required)
- Merged branch builds and passes: `pytest -q`, `cd app && npm run typecheck`, `npm run build`, existing browser tests (`npm run test:e2e:shell`, `:flow`, `:mock`).
- Backend gaps from Part A closed or hidden (checkup, notifications, push).
- `GET /api/capabilities` reports `mode`, `sim`, `live`, `groups`, `nl_parse`, `results`, `checkup`, `reminders`, `split`, `traffic_google`, `events`, `learning` truthfully.
- Run the real flow end to end against a started backend and simulator: plan a Munnar trip, switch to Simulation, add rain at 11:00 in the simulator, see a proposal in the Trip tab within one minute, accept it, see the itinerary change. Record the steps and result.

### D2. Mode toggle and simulator control from the app (required)
- Mode toggle as C2.
- Simulator drawer rewritten against the simulator service (C1): clock and speed (1x, 10x, 60x, pause), add weather, traffic jam, closure, crowd, start a scenario (rain at noon, landslide closure, lingerer delay, traffic jam), reset, and a log of actions.
- Monitor status line: "Monitor last ran 20 s ago" from `GET /api/monitor/status`.
- "Open full simulator panel" link.

### D3. Professional look and feel (required)
Implement `2_DESIGN.md`: the new palette and tokens, fonts, intro splash, onboarding, welcome page, animations, empty states, loading skeletons, error states, and accessibility. Regenerate screenshots at 390 px and 1280 px for every state.

### D4. Features to show if they exist (hidden when the capability is false)
- Recommended popup (Discover), place search and import, insights (`GET /api/results` learning section), learning summary, reminders and notifications, push, group split.

### D5. Deployment files (required)
Implement `3_DEPLOYMENT.md`: build scripts, `wrangler.toml` for Pages, tunnel config template, start scripts, and the runbook.

### D6. Not in scope
Flutter app (after 18 Dec; the finished web app and `docs/APP_SPEC.md` are its blueprint), native push beyond web push, new ranking models, anything that needs data we do not have.

---

## Part E. Acceptance (the whole thing is done when all are true)

| # | Check | How |
|---|---|---|
| E1 | `pytest -q` green on `integration-v2` | paste the last line |
| E2 | `cd app && npm run typecheck && npm run build` green | paste |
| E3 | Browser tests green: shell, flow, mock, backend, pwa | paste counts |
| E4 | Both mode paths work: Live (real weather or mock) and Simulation | steps from D1 recorded |
| E5 | Toggling mode with the simulator stopped shows a clear warning, not a crash | manual + test |
| E6 | The simulator panel and the in-app drawer both change the same world (clock set in one shows in the other) | manual |
| E7 | `?mock=1` works with no backend at all | manual |
| E8 | Lighthouse (mobile) on the built app: Performance 80+, Accessibility 95+, PWA installable | report the scores |
| E9 | Intro shows once, can be skipped, never blocks a returning user; `prefers-reduced-motion` turns animation off | manual |
| E10 | Deployed: app opens on the public URL on a phone, installs, and the mode toggle works through the tunnel | `3_DEPLOYMENT.md` section 8 |
| E11 | No secrets or `.env` in git; `git ls-files \| grep -E "\.env$\|\.db$\|node_modules"` is empty | paste |
| E12 | Commits authored by Faiz only, no co-author lines | `git log --format=%an%n%b \| sort -u` |

## Part F. Schedule

| Date | Target |
|---|---|
| Wed 9 Dec | A1 to A6 done; prompt phase 1 (merge) started |
| Thu 10 Dec | Phases 1 and 2 done: merged, contract fixed, mode toggle and simulator drawer working |
| Fri 11 Dec | Phase 3: design, intro, animation |
| Sat 12 Dec | Decision gate (and Flutter go/no-go). Phase 4: deployment live on the public URL |
| Sun 13 Dec | Bug fixes from phone testing |
| Mon 14 Dec | Integration freeze: only fixes |
| Tue 15 to Thu 17 Dec | Rehearse the demo twice; offline fallback rehearsal |
| Fri 18 Dec | Exhibition |

## Part G. Risks

- The merged backend is untested until Claude Code runs it. Expect a day of fixing.
- Teammates' code was written against sketches; some of it may fail on first real run. The checklists find this.
- The simulator panel is open to anyone with its URL unless protected (see deployment, section 6).
- The Google Places and Routes keys cost money if abused; keep them server-side only.
- Cloudflare Tunnel depends on the exhibition venue's internet. The offline demo (`start-demo`) on localhost is the fallback and must be rehearsed.
