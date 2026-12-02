# FAIZ_V2_BUILD.md — build the traveller web app (branch `faiz-v2`)

**Reader: Claude Code.** Read this whole file and `docs/API_V2.md` before touching anything. Work through the phases in order. Do not skip ahead. Stop and report at the end of every phase.

**Owner:** Mhd Faiz. **Project:** Orbis, Dynamic Smart Tourism Planner (Saintgits BTech final-year project). **Exhibition:** 18 Dec 2026. **Today:** 2 Dec 2026.

---

## 0. What we are building and why

Orbis today has a FastAPI backend (`backend/`) and a React dashboard (`dashboard/`) that is really a monitoring and editing console. We are adding a separate **traveller app** in `app/`: the thing a tourist actually uses on a phone. It plans a trip, shows the itinerary, edits it, follows the trip live, handles weather/closure/delay proposals, and does group trips.

Target end state (one monorepo, one backend, two web front ends):

```
orbis/
  backend/            FastAPI engine (exists). Serves BOTH front ends.
  dashboard/          Existing monitoring console. Becomes /console.
  app/                NEW. Traveller PWA. Served at /.
  shared/             NEW. Code used by both dashboard and app (types, api, hooks).
  mobile/             LATER. Flutter app built from app/ as a blueprint. Do NOT create now.
  design/design-tokens.json   NEW. Single source for colours/spacing/type.
  docs/               API_V2.md, FAIZ_V2_BUILD.md, APP_SPEC.md, screens/
```

The app in `app/` is also the **blueprint for a future Flutter app**. So everything you build must be documented well enough (APP_SPEC.md, screenshots, mock data, flow tests) that another agent can rebuild it natively without guessing. Keep UI logic out of components where practical so it is easy to port.

### Base branch (important)
Start from **`v1-complete`** (head was `62498cf`). It is the newest and most complete branch: v1-integration + env-update agent + group trips. Do NOT start from `main` (stale) or `ex-base`. Group trips already exist in the backend (`/api/trips/...`, Bearer auth). Do not invent a second group API.

### Teammates (context only, do not edit their areas)
- Lakshmi: runtime mode (Live/Simulation), simulator endpoints, reminders, push, check-up.
- Vinayak: scheduler/ALNS, live tracking, traffic providers.
- Meenakshi: LLM recommender, natural-language parse, results.
Their endpoints are described in `docs/API_V2.md`. They may not exist yet. The app must work without them (capabilities + mocks).

---

## 1. Rules for Claude Code (read twice)

**Git**
1. Work only on branch `faiz-v2`. Never push to or commit on `main`, `v1-integration` or `v1-complete`.
2. **Commit author is Mhd Faiz only.** Do NOT add `Co-Authored-By`, `Claude-Session`, "Generated with Claude Code" or any other attribution/trailer line to any commit message, PR description or file. One-line commit messages, imperative mood, e.g. `Add capabilities endpoint`.
3. One commit per step (steps are numbered below). Small commits. Do not squash.
4. Do not `git push --force`. Push `faiz-v2` to `origin` only when a phase is complete and checks pass, or when Faiz asks.
5. Never commit secrets or runtime files: `.env`, `.env.local`, `*.db`, `runtime.db`, keystores, VAPID private keys, `node_modules`, `dist`, `.venv`. Check `git status` before each commit.

**Scope**
6. Do NOT change scheduler, ALNS, monitor, recommender or agent logic. Backend changes are limited to: capabilities endpoint, static file serving, env/example/script changes, and tests for those.
7. Contract: never rename, remove or retype a field listed in `docs/API_V2.md` or in `dashboard/src/types.ts`. Adding is fine.
8. Do not add heavy dependencies without need. Allowed: `react-router-dom` (or keep simple state routing), `vite-plugin-pwa` is NOT used (write the service worker by hand, see Phase 6). Prefer what the dashboard already uses (React 18, Vite 5, TypeScript strict, leaflet, @dnd-kit).
9. TypeScript is strict with `noUnusedLocals`/`noUnusedParameters`. Code must pass `tsc` with zero errors.

**Honesty**
10. After every phase, report: what was done, what commands you ran, what passed, what you could NOT verify. Never say something works unless you ran it. If a check cannot run (no network, no phone, no DB), say so plainly.
11. If a file path or name here does not match the repo, trust the repo, note the difference, and continue. If something blocks you for more than two attempts, stop and ask.

**Style**
12. Windows/PowerShell friendly commands for Faiz (he is on Windows). Use cross-platform npm scripts. Note: in PowerShell, setting an env var to an empty string deletes it, so same-origin builds use a `.env.production` file with `VITE_API_URL=` instead of shell tricks.

---

## Phase 0 — Recon, branch, baseline

**Goal:** know the repo, create the branch, prove the baseline is green before changing anything.

0.1 `git fetch --all --prune`, then `git switch -c faiz-v2 origin/v1-complete` (if `origin/v1-complete` is missing, try remote `github`). Report the starting commit hash.

0.2 Put `docs/API_V2.md` and `docs/FAIZ_V2_BUILD.md` on the branch if not already there (Faiz places them). Commit: `Add v2 contract and build instructions`.

0.3 Recon. Read and summarise in 15 lines or fewer:
- `backend/app/main.py` (`create_app`, routers, CORS, middleware).
- `backend/app/config` / settings (how env vars are read: `WEATHER_MODE`, `RECOMMENDER_MODE`, `RECOMMENDER_FALLBACK`, `ITINERARY_STORE`, `DATABASE_URL`, `CORS_ORIGINS`, `MONITOR_TOKEN`, `ROUTING_MODE`, `ALNS_ITERATIONS`).
- `dashboard/src/`: `App.tsx`, `api.ts` (`EditBackend`, `httpBackend`), `mock.ts` (`mockRequested()` and `MockBackend`), `types.ts`, `groups/api.ts`, `useEditor`, `pipeline/`, map component, colour/format helpers.
- `dashboard/vite.config.ts`, `tsconfig*.json`, `package.json` scripts, Playwright scripts.
- `scripts/` (esp. `apply_orbis_schema.py`), `.env.example`, `README`.
- Existing tests (`backend/tests` or similar).

0.4 Baseline checks. Run and record results:
```
python -m venv .venv ; .venv\Scripts\activate        # Windows (skip if already set up)
pip install -r backend/requirements.txt
pytest -q
cd dashboard ; npm ci ; npm run build ; cd ..
```
If the dashboard has a type-check/e2e script that can run offline (`?mock=1`), run it too.

**Acceptance:** branch exists, baseline numbers recorded (tests passed/failed, build ok). If baseline is red, report which tests fail and whether they were failing before you touched anything. Do not fix unrelated failures unless trivial.

**Report and stop.**

---

## Phase 1 — Backend: capabilities, real-use env, serving both front ends

**Goal:** the backend tells the app which features exist, runs in "real use" settings by config (not by changing code defaults), and serves the app at `/` and the console at `/console`.

### 1.1 `GET /api/capabilities`
Implement exactly as in `docs/API_V2.md` section 2. New file `backend/app/capabilities.py` with an `APIRouter`, include it in `create_app()`.

- Detect features by whether a route **path** is registered on the app (`request.app.routes`, use `getattr(r, "path", None)`), using `FEATURE_PATHS` from the contract. Paths must match the contract string exactly, including `{itinerary_id}`.
- `traffic_google` = `TRAFFIC_PROVIDER == "google"` and `GOOGLE_MAPS_API_KEY` is set.
- `groups` and `agent` are true on this base (their routes exist). Verify from the registered routes rather than hardcoding.
- Response: `{"version": 2, "features": {...}}`. Never raises.
- Test `backend/tests/test_capabilities.py` (use the existing test client pattern): returns 200; has `version == 2`; all 12 keys present; `groups` and `agent` true; for a feature path that is not registered the flag is false; registering a dummy route at `/api/mode` on a throwaway app flips `mode` to true.

Commit: `Add capabilities endpoint`.

### 1.2 Real-use environment (config, not code)
Do NOT change code defaults in settings. Instead:
- Update `.env.example` with a clearly commented "real use" block:
  ```
  # --- Real use (phones, exhibition) ---
  ITINERARY_STORE=postgres
  DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/postgres   # Supabase connection string
  WEATHER_MODE=live
  RECOMMENDER_MODE=live
  RECOMMENDER_FALLBACK=canned
  CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174
  MONITOR_TOKEN=change-me
  MONITOR_LOOKAHEAD_HOURS=24
  ORBIS_TIMEZONE=Asia/Kolkata
  ```
  Keep placeholder values only. Never real secrets.
- Add `scripts/start-real.ps1` and `scripts/start-real.sh`: load `.env`, run `python scripts/apply_orbis_schema.py` only when `ITINERARY_STORE=postgres` and `DATABASE_URL` is set, then `uvicorn backend.app.main:app --host 0.0.0.0 --port 8000`. (Check the real module path used by the repo and use that.)
- Add `scripts/start-demo.ps1` / `.sh` for offline demo: memory store, `WEATHER_MODE=mock`, `RECOMMENDER_FALLBACK=canned`. This is the safe fallback if the internet or Supabase fails at the exhibition.
- Document both in `docs/RUNNING.md` (short): how to start, what each mode needs, how to tell which store is active (`/api/health` or startup log; if neither shows it, add the store name to the `/api/health` response as an added field only).
- Note in `docs/RUNNING.md` that `make_repository` silently falls back to memory if Postgres is unavailable, and how to detect that (log line / health field).

Commit: `Add real-use and demo env scripts`.

### 1.3 Serve both front ends from the backend
Goal: one process, one address: app at `/`, console at `/console`, API at `/api`.

- Dashboard: in `dashboard/vite.config.ts` set `base: "/console/"` for production builds only (dev server keeps `/`). Add `dashboard/.env.production` containing exactly `VITE_API_URL=` (empty, same origin). Verify `API_URL` logic in `api.ts` treats empty string as same-origin (`""` must not fall back to `http://localhost:8000` when the variable is defined but empty; fix with `??` vs `||` carefully, test both).
- Backend: add `backend/app/static_serving.py` with a function `mount_frontends(app, repo_root)` called at the **end** of `create_app()` after all routers:
  - If `app/dist` exists: mount `/assets` from `app/dist/assets`; serve other files in `app/dist` (manifest, `sw.js`, icons) by exact path.
  - If `dashboard/dist` exists: serve under `/console` the same way (`/console/assets`, SPA fallback to `dashboard/dist/index.html`).
  - SPA catch-all for `/` and unknown non-API paths → `app/dist/index.html`. `/console/{path}` unknown → `dashboard/dist/index.html`.
  - Paths starting with `api/` that are not matched must still return the normal JSON 404 envelope, never HTML.
  - Path traversal guard: resolve the requested file and require it to be inside the dist directory.
  - `sw.js` must be served with `Cache-Control: no-cache` and `Service-Worker-Allowed: /`. Hashed assets can be long-cached.
  - If a dist directory does not exist, skip silently (dev mode).
- Tests `backend/tests/test_static_serving.py` using `tmp_path` fake dist folders: `/` returns index; `/console/` returns the dashboard index; `/some/deep/link` returns app index; `/api/unknown` returns JSON 404 with `error.code == "not_found"`; `/../etc/passwd`-style traversal returns 404; `sw.js` has `no-cache`.

Commit: `Serve app at / and dashboard at /console`.

### 1.4 Verify
```
pytest -q
cd dashboard ; npm run build ; cd ..
uvicorn backend.app.main:app --port 8000     # then open /console/ and /api/capabilities
```
**Acceptance:** all tests pass (old + new); `/api/capabilities` returns the 12 features with `groups` and `agent` true; `/console/` loads the dashboard from the backend; `/api/health` unchanged; the dev server on 5173 still works with `npm run dev`.

**Report and stop.**

---

## Phase 2 — `shared/` refactor (no behaviour change)

**Goal:** dashboard and app use the same types, API client, editor hook, formatters and mock backend. Zero visible change in the dashboard.

2.1 Create `shared/` as a TypeScript source folder (no build step of its own; both Vite projects import it by alias). Use `git mv` so history follows. Move from `dashboard/src/` (names may differ, check the repo):
- `types.ts` → `shared/types.ts`
- `api.ts` → `shared/api.ts` (keep `API_URL` logic; export `EditBackend`, `httpBackend`)
- `mock.ts` (+ its fixtures) → `shared/mock.ts`
- `groups/api.ts` → `shared/groups.ts`
- editor logic (`useEditor`, diff helpers) → `shared/editor/`
- format helpers (time, duration, money, distance), category colours → `shared/format.ts`, `shared/colours.ts`

2.2 Wire the alias. In both `dashboard/vite.config.ts` and (later) `app/vite.config.ts`: `resolve.alias: { "@shared": path.resolve(__dirname, "../shared") }` and `server.fs.allow: [".."]` (already present in the dashboard). In `tsconfig.json`: `"paths": { "@shared/*": ["../shared/*"] }` and include `../shared`. Replace dashboard imports with `@shared/...`.

2.3 Shared code must not import from `dashboard/` or `app/`. It may depend on `react` (hooks) and `leaflet` only if the editor already does; if so, add them as peer deps documented in `shared/README.md`. Keep React components out of `shared/` except tiny pure helpers. Components stay in each project.

2.4 Dependency note: `shared/` files import packages that are installed in `dashboard/node_modules` and `app/node_modules`. To make resolution work from `shared/`, add `resolve.dedupe: ["react", "react-dom"]` in both Vite configs.

2.5 Verify with the dashboard only:
```
cd dashboard ; npx tsc --noEmit ; npm run build
npm run dev          # open /?mock=1 and click through plan, edit, delete, undo
```
Run the existing Playwright scripts that work offline (`e2e.mjs`, `e2e-demo.mjs`, `screenshots.mjs`) and confirm they still pass. If a script has hard-coded paths into `src/`, fix them.

**Acceptance:** `tsc` clean, dashboard build ok, `?mock=1` plan/edit/undo behaves as before, Playwright (offline ones) pass. Commits, one per logical move: `Move types to shared`, `Move api client to shared`, `Move mock backend to shared`, etc.

**Report and stop.**

---

## Phase 3 — Runtime API client and mocks for every v2 endpoint

**Goal:** the app can be built and demoed with zero dependency on teammates' code. Every endpoint in `docs/API_V2.md` has (a) a typed client function, (b) a mock that returns the contract's example shape, (c) a capability gate.

3.1 `shared/runtimeApi.ts` — typed client for sections 2–7 of `docs/API_V2.md`:
- `getCapabilities()`, `getMode()`, `setMode(body)`
- Simulation: `simClock`, `setSimClock`, `postSimEvent`, `listScenarios`, `startScenario`, `pauseRun/resumeRun/stopRun`, `getRun`
- Live: `postPosition`, `getLive`
- `getCheckup`, `getNotifications(itineraryId, since)`, `getPushKey`, `subscribePush`
- `nlParse(text)`, `getResults()`
- Helper `navigateUrl(lat, lon)` returning `https://www.google.com/maps/dir/?api=1&destination=LAT,LON&travelmode=driving`.
- All errors are parsed from the `{"error":{code,message,details}}` envelope into one `ApiError` class with `.code`, `.message`, `.status`. `message` is shown to the user as is.

3.2 Types for every request/response in `shared/types.ts` (add, never change existing): `Capabilities`, `ModeState`, `SimEvent` (union by `type`), `ScenarioRun`, `LiveState` (with the status enum from the contract), `CheckupItem`, `AppNotification`, `NlParseResult`, `Results`.

3.3 Mocks. Extend `MockBackend` in `shared/mock.ts` so `?mock=1` turns everything on:
- `getCapabilities()` returns all features true in mock mode.
- A tiny in-memory simulator: virtual clock, injected events, a scripted scenario run (`rain_at_noon`, `landslide_closure`, `lingerer_delay`, `traffic_jam`) that produces a proposal for the existing proposals flow after a few ticks, so Accept/Decline can be demoed offline.
- `getLive()` / `postPosition()` returns a `LiveState` derived from the mock itinerary and the posted position (status `travelling`/`at_stop`, `minutes_behind`, `eta_next`).
- `nlParse(text)` does simple rule parsing (destination by known region names, "N days", "from <date>", interests keywords, budget digits) and returns `{preferences, missing, assumptions, source: "rules"}`. Never invents a place or date silently; list assumptions.
- `getNotifications()` returns what the mock simulator generates.
- `getResults()` returns a small placeholder with a clear `"placeholder": true` field (the contract allows added fields).
- Mock data must be reproducible (seeded or fixed), so screenshots and flow tests are stable.

3.4 Capability handling in the client: `useCapabilities()` hook: calls `getCapabilities()` once on start; on failure (old backend with no endpoint, 404) treat as "only the v1 features" `{groups:false, agent:false, everything else:false}`; never crash. `?mock=1` forces mock backend and all features on.

3.5 Unit-level tests (Vitest if already used, otherwise a plain TS test script run with `tsx`; add `vitest` as a dev dependency only if the repo has no test runner): error envelope parsing, `navigateUrl`, `nlParse` mock on the example sentence from the contract, capabilities fallback.

**Acceptance:** `tsc` clean; tests pass; dashboard still builds (it may ignore the new client).

**Report and stop.**

---

## Phase 4 — `app/` scaffold, design tokens, shell

**Goal:** an installable-looking empty app with the right shell, tokens and routing, running on port 5174 against the backend or `?mock=1`.

4.1 Scaffold `app/` by hand (Vite + React 18 + TS strict, same versions as dashboard): `package.json` (`dev` on port **5174** strict, `build`, `preview`, `typecheck`), `vite.config.ts` (alias `@shared`, `server.fs.allow [".."]`, dedupe react), `tsconfig.json`, `index.html` (viewport-fit=cover, theme-color, apple-touch-icon, manifest link), `src/main.tsx`, `src/App.tsx`. Production build uses `app/.env.production` with `VITE_API_URL=` (same origin). Dev uses `VITE_API_URL=http://localhost:8000` default.

4.2 `design/design-tokens.json` and generated CSS variables. Tokens (these match the existing dashboard look):
```
ink #17252A   primary #2B7A78   primary-soft #DEF2F1   page #F3F5F5   card #FFFFFF
line #D5DDDF  muted #5B6B70     ok #2F855A   warn #B7791F   danger #B3382C
radius 8px (cards) / 6px (controls)   fonts: IBM Plex Sans (+ Plex Mono for numbers/times)
```
Add spacing scale (4/8/12/16/24), type scale, tap target min 44px. Add `scripts/gen-tokens.mjs` that reads the JSON and writes `app/src/theme.css` (and `shared/tokens.ts`). The Flutter app will read the same JSON later.

4.3 Shell (`app/src/shell/`):
- **Mobile (< 768px):** top bar (app name, mode chip), content, **bottom tab bar** with 5 tabs: Plan, Itinerary, Trip, Group, More. Safe-area insets respected. Active tab uses primary, others muted.
- **Wide (≥ 768px):** left rail instead of bottom bar, content max width ~960px.
- Tabs without data show clear empty states ("No trip yet. Plan one to get started."). Tabs for features missing from capabilities are hidden or show "Not available on this server" (decide per tab: Group hidden if `!groups`).
- Mode chip visible on every screen: shows `Live` or `Simulation` from `getMode()` when `mode` is a capability, otherwise "Demo" in mock mode, otherwise hidden.
- Offline banner when `navigator.onLine` is false.
- State: current itinerary id lives in app state and in `localStorage` ("My trips"), see Phase 5.6. Simple state-based routing or `react-router-dom`; hash routing is fine and avoids server config.
- Icons: simple inline SVG components (no icon font download).

4.4 PWA basics now (full PWA in Phase 6): `app/public/manifest.webmanifest` (name "Orbis", short_name "Orbis", `start_url: "/"`, `scope: "/"`, `display: standalone`, theme/background colours from tokens, icons 192/512 + maskable). Generate simple icons with a script (teal square, white "O" mark) into `app/public/icons/`.

4.5 Verify: `cd app ; npm i ; npm run typecheck ; npm run dev`; open `http://localhost:5174/?mock=1`, switch tabs at 390px and 1280px widths.

**Acceptance:** shell renders at both widths, tabs switch, capability-gated tabs behave, tokens come from JSON, `tsc` clean, `npm run build` succeeds.

**Report and stop.**

---

## Phase 5 — Screens (in this order)

General rules for all screens: mobile first (390px), 44px tap targets, every async action has loading, success, and error states (error text comes from `ApiError.message`), no layout shift, no blocking `alert()/confirm()` (use in-app dialogs/sheets), all state testable in `?mock=1`. Reuse shared editor logic and existing types. Add `data-testid` attributes on key elements (used by Playwright in Phase 7).

### 5.1 Plan screen (tab: Plan)
- Form fields mapped exactly to `Preferences` in `shared/types.ts`: destination/region (select from `/api/pois` regions or known list; check what `regionPois` offers), start date, number of days, budget (+ currency default INR), daily start/end time, travel mode, interests (chips), must-visit (search `searchPois`), group size, accessibility toggle, weather condition. Sensible defaults; validation with plain messages.
- **Plain-language box** at the top, shown only if `capabilities.nl_parse` (always on in mock): textarea + "Fill the form" button → `nlParse(text)`. It never plans. It fills the form, then shows `missing` (highlight those fields) and `assumptions` (small list the user can read). Show `source` as a subtle badge ("rules" or "AI").
- "Plan my trip" → `POST /api/plan`. Planning can take up to a minute: show a **full-screen planning progress screen** with staged hints that change on a timer (e.g. "Finding places", "Checking weather", "Building your route", "Optimising the day order"). Allow Cancel (abort the request). Don't block the UI thread. On success go to Itinerary tab and save to "My trips". On error show the message and keep the form values.
- Reuse the `STAGES` idea from the dashboard.

### 5.2 Itinerary screen (tab: Itinerary)
- Day tabs (horizontal chips). Per day: ordered stop cards (time window, name, category colour, duration, travel time to next, cost), day totals, warnings.
- Map (leaflet, same tile config as dashboard) with numbered markers and route line for the selected day. Map is collapsible on mobile (default: half-height at top, expandable to full).
- **Editing on mobile** using the existing editor logic from `shared/editor` (do not re-implement the rules): per stop action sheet with Delete, Replace, Move to another day, Change duration. Reorder via drag handle (`@dnd-kit`, with touch sensors and activation delay) and as fallback "Move up / Move down" buttons.
- Delete shows **replacement suggestions** (`suggestions` endpoint) in a bottom sheet; "Remove without replacing" is also offered. After any edit: Undo snackbar (calls `undo`) lasting several seconds.
- **Versions:** "History" sheet listing versions (`versions`), preview diff summary, Restore (`restore`). Stale `base_version` → 409 → show "This trip changed elsewhere. Reload?" and reload head.
- Optimistic UI only where the editor already does; otherwise show a small pending state.
- Read-only banner if the itinerary is a past trip.

### 5.3 Trip screen (tab: Trip)
- Header card: **next stop** (name, time, `eta_next`, minutes behind/ahead from `getLive`), with a big **"Navigate in Google Maps"** button using `navigateUrl` (opens in new tab/app).
- Live position (only if `capabilities.live`): "Share my location" toggles geolocation watch (foreground only), posts at most one position per 8 seconds (contract), shows status. In Simulation mode the simulator supplies position instead; hide the toggle then (`gps == "simulator"`).
- **Conditions card:** `getConditions` / weather/closure info for today.
- **Suggested changes:** pending proposals (`GET /api/proposals?itinerary_id=&status=pending`, poll every 10 s while the tab is visible). Each card: plain-language reason (label per `source`: `monitor_rain`, `monitor_fog`, `monitor_closure`, `user_delay`, `monitor_peak`; unknown sources get a generic label, never crash), what changes (diff of stops), **Apply** (`accept` with `base_version`) and **Decline** (`decline` with optional note). Applying shows Undo.
- "I'm running late" quick action (`POST /delay` with day, minutes, from_time).
- **Check-up** (if `capabilities.checkup`): list from `getCheckup`; empty list shows "All good".
- **Notifications** (if `capabilities.reminders`): poll `getNotifications(since)` every 5 s while visible; show as a list and in-app toasts; severity colours.
- **Simulator drawer** (only if `capabilities.mode` and `capabilities.sim` and mode is `sim`): clock set, inject rain/closure/traffic/crowd/clear, scenario picker + start/pause/resume/stop, run status polled every 2 s. Collapsed by default; clearly labelled "Simulation".

### 5.4 Group tab
- Only if `capabilities.groups`. Use the **existing** group client in `shared/groups.ts` (Bearer tokens; `POST /api/trips`, `/join`, `PUT /members/{id}/preferences`, `GET /api/trips/{code}`, `POST /api/trips/{code}/plan`). Do not create new group endpoints and do not invent headers.
- Flows: create group trip (shows trip code + shareable link `…/?trip=CODE`), join with code, set my preferences, member list, owner presses "Plan together", then the resulting itinerary opens in the Itinerary tab.
- Opening the app with `?trip=CODE` jumps to join (same convention the dashboard already uses). Store trip code + member id + token per trip in `localStorage`.

### 5.5 More tab
- **Install**: show an "Install Orbis" button using the `beforeinstallprompt` event on Android/Chrome; on iOS show short Add to Home Screen instructions (Share → Add to Home Screen). Hide when already installed (`display-mode: standalone`).
- **Permissions centre**: location, notifications — each row shows current state, why we ask, and a button to request. Notifications: only if `capabilities.push` and `getPushKey()` succeeds; explain iOS needs the installed app (iOS 16.4+). Never prompt on load; only on button press.
- **Mode** (if `capabilities.mode`): current mode and a switch; switching asks for confirmation (in-app dialog).
- **Insights** (if `capabilities.results`): render `getResults()` generically as sections of metric→value tables (contract: flat objects of named sections).
- **My trips** list (see 5.6), **Server** info (API base, backend health, store type if exposed), version/build.
- Link "Open monitoring console" → `/console/` (only when served by backend).

### 5.6 My trips (local storage)
- `localStorage` key `orbis.trips.v1`: array of `{ itinerary_id, title (destination + dates), created_at, kind: "solo"|"group", trip_code?, member_id?, token? }`. Wrap all reads/writes in try/catch (storage can throw or be empty).
- Add on successful plan/join; remove from list on user action (not from the server). Opening a trip loads it from the backend; if 404 show "This trip is no longer on the server" and offer removal.
- Last opened trip reopens at app start.

**Acceptance for Phase 5:** with `?mock=1` a person can do the whole flow on a 390px screen without errors: plan (with NL fill) → itinerary → edit/delete with replacement → undo → history/restore → trip screen: run `rain_at_noon`, see a proposal, Apply, Undo → group create/join (if the mock supports it; else against the real backend) → More. Commit per screen. `tsc` clean, `npm run build` ok.

**Report after each screen (or at least after 5.2 and 5.6) and stop at the end of the phase.**

---

## Phase 6 — PWA, permissions, phones, HTTPS

6.1 **Service worker** `app/public/sw.js` (hand-written):
- Precache the app shell (`/`, built assets list injected at build by a small Vite plugin or a post-build script that writes the asset list; keep it simple and correct).
- **Never cache `/api/*`** (network only). Map tiles: runtime cache with a size cap (stale-while-revalidate, max ~200 entries) for offline-ish maps.
- Navigation requests fall back to cached `index.html` when offline.
- Versioned cache name; delete old caches on activate; `skipWaiting` + `clients.claim` guarded by a user-visible "Update available" prompt (optional).
- Push handler (`push` event → `showNotification(title, {body, tag})`; `notificationclick` → focus/open the app) written to the contract payload `{title, body, tag}`.
- Register from `app/src/pwa/register.ts` only in production builds and only when `serviceWorker` is supported.

6.2 **Permissions and APIs** in `app/src/pwa/`: geolocation wrapper (foreground watch, throttle to 8 s, clean stop), Wake Lock helper (keep screen on while Trip tab is active and tracking), notification permission helper, install prompt helper. All feature-detected; unsupported browsers degrade silently with an explanatory line in the Permissions centre.

6.3 **Web Push** (only if `capabilities.push`): fetch VAPID public key via `GET /api/push/key`, subscribe, `POST /api/push/subscribe`. Treat a 503 as "Push isn't set up on this server" (not an error toast).

6.4 **Phone testing over HTTPS** (phones need HTTPS for service workers, geolocation, install): write `docs/PHONE_TESTING.md`:
- Build both front ends, run backend on `0.0.0.0:8000`, expose with an HTTPS tunnel (`cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`), open the printed https URL on the phone.
- Same-origin means no CORS config needed. Document how to install to home screen on Android and iOS, and how to grant permissions.
- Add npm scripts at repo root or in `app/`: `build:all` (build dashboard and app), and a PowerShell script `scripts/build-all.ps1`.

6.5 Lighthouse-style checks you can run locally (if Chrome/Lighthouse is available): installable, SW registered, offline start works. If not runnable here, list them as manual checks for Faiz in `docs/PHONE_TESTING.md`.

**Acceptance:** production build served by the backend at `/` works; app is installable on desktop Chrome; offline reload shows the shell and a clear offline message for data; no `/api` responses in the SW cache. Say clearly what you could not test (real phone, iOS, push delivery).

**Report and stop.**

---

## Phase 7 — Tests, screenshots, blueprint docs

7.1 **Static checks:** `tsc --noEmit` for `shared`, `dashboard`, `app`; `pytest -q`; all builds.

7.2 **Playwright flow tests** in `app/tests/` (reuse the repo's Playwright setup/version; do not add a second test runner):
- `flow-mock.spec`/`.mjs` at 390×844 against `?mock=1`: plan via NL box → loading screen → itinerary → delete with replacement → undo → history/restore → trip screen scenario → apply proposal → My trips persists after reload.
- `flow-backend.spec`: same minimum flow against the real backend started in demo mode (memory store, mock weather, canned recommender). Skip gracefully if the backend can't start.
- Capability test: stub `/api/capabilities` to all false and assert gated UI is hidden and nothing throws.
- Console must have no errors during flows (assert).

7.3 **Screenshots** into `docs/screens/` (390×844 and 1280×800), one per key state: plan form, NL filled with missing/assumptions, loading, itinerary (map + list), delete sheet with replacements, history sheet, trip screen (next stop + Navigate), proposal card, simulator drawer, group, more/permissions, empty states, offline banner, error state. Stable mock data so reruns do not diff noisily.

7.4 **`docs/APP_SPEC.md`** — the Flutter blueprint. For each screen: purpose, layout (with the screenshot path), components, data it reads (endpoint + fields), actions (endpoint + body), states (loading/empty/error/offline), capability gates, copy strings, edge cases, and the exact rules (e.g. 8 s position throttle, 10 s proposal poll, 5 s notification poll, 2 s run poll, undo snackbar behaviour, `?trip=CODE` handling, My trips storage shape, Navigate deep link). Also: navigation map, token reference to `design/design-tokens.json`, error envelope handling, local storage keys, and a "behaviours that must match the web app" checklist. Link to mock data files and flow tests as the acceptance suite for the Flutter port.

7.5 **Docs refresh:** root `README.md` section "Repo layout and how to run" (backend, dashboard at /console, app at /, shared, tests, tunnel). `docs/RUNNING.md` (from 1.2) and `docs/PHONE_TESTING.md` (from 6.4) finalised.

**Acceptance:** all checks green or explicitly reported; screenshots present; APP_SPEC covers every screen.

**Report and stop.**

---

## Phase 8 — Integration with teammates (repeatable, as PRs arrive)

When Lakshmi, Vinayak or Meenakshi merge their branches into `v1-integration`:
8.1 `git fetch`; `git merge origin/v1-integration` into `faiz-v2` (resolve conflicts; they are most likely in `main.py`, `requirements.txt`, `.env.example`).
8.2 Start the real backend. `GET /api/capabilities` should now show the feature as true. Run the contract's acceptance check (section 9 of `docs/API_V2.md`) for that feature.
8.3 Run the app against the real backend (not `?mock=1`) and test that feature's screen. If the real response differs from the contract example, **do not patch around it silently**: list the differences, fix the mock to match the contract, and tell Faiz so he can settle it with the teammate.
8.4 Add or extend a Playwright test for that feature. Commit: `Integrate <feature>`.

---

## Definition of done (for this branch)

- [ ] `pytest -q` green; capabilities and static-serving tests included.
- [ ] `tsc` clean in `shared`, `dashboard`, `app`; both production builds succeed.
- [ ] Backend serves app at `/`, console at `/console/`, API at `/api`, one port.
- [ ] `/api/capabilities` works and the app hides what is missing.
- [ ] `?mock=1` demos every feature offline; flows pass in Playwright.
- [ ] Real-use env documented and scripts exist (`postgres` + live weather + canned fallback); demo env scripts exist.
- [ ] PWA installable; SW never caches `/api`; permissions are requested only on button press.
- [ ] `docs/APP_SPEC.md`, screenshots, `docs/RUNNING.md`, `docs/PHONE_TESTING.md` exist.
- [ ] No secrets or runtime files committed; every commit authored by Mhd Faiz with no attribution trailers.
- [ ] Final report lists everything not verified (real phone, iOS, push delivery, Supabase connection, Google traffic key).

## Known risks to watch

- Planning can take up to a minute: never time out the request early on the client; show the progress screen.
- `make_repository` silently falls back to memory when Postgres is unreachable: check the store actually in use before trusting persistence.
- Empty-string env var in PowerShell deletes the variable: use `.env.production`.
- Capability detection depends on exact route path strings: if a teammate changes a path, the feature stays off. Fix the path, not the detector.
- Group trips already exist with Bearer auth: use the existing client only.
- `lakshmi-new` branch has unrelated history and a leaked OAuth secret in its history: do not merge or cherry-pick from it; Faiz must have the secret revoked.
- Flutter (`mobile/`) is intentionally out of scope for this branch. A decision gate is planned for Sat 12 Dec after `docs/APP_SPEC.md` is complete.
