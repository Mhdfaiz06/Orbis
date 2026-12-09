# integration-v2: final report

Branch `integration-v2` (from `origin/faiz-v2` f0857cf), Wed 9 Dec 2026. Step-by-step log with every command and result:
`docs/webapp/PROGRESS.md`. Pull request: https://github.com/Mhdfaiz06/Orbis/pull/15 into `v1-integration`, "Integrate v2 branches and new web app".

## 1. What was merged

| Commit | What |
|---|---|
| e4fcdea | the four plan files in `docs/webapp/` (`.gitignore` hid them: `!docs/webapp/*.md` added) |
| b45a914 | carried over the uncommitted faiz-v2 fix: the app survives a partial v2 server (missing mode clock, 404 notifications/check-up) |
| b90ddc4 | merge `origin/meenakshi-v2` (3f50ae6): clean |
| d615664 | Meenakshi's data-check test no longer needs a git-ignored generated file |
| 10935ee | merge `origin/v2_vinayak` (6a026cd): routes.py, capabilities.py, main.py conflicts resolved per doc 1 part B |
| cf6ec4d | merge `origin/lakshmi-v1` (aef3ee2): .env.example, main.py, planner.py (decision C3) |
| 8227553 | phase 1: notifications, check-up, push, monitor-loop reminders, truthful capabilities |
| 4fd457d | phase 2: separate simulator service, mode toggle, simulator drawer, end-to-end Simulation test |
| 6a16d96 | phase 3: new look, intro and onboarding, motion, Discover and Learning, Lighthouse fixes |
| 1b80857 | phase 4: deployment files, production check, live tracking bound to the runtime, this report |

Not merged, as instructed: `lakshmi-new`, `lakshmi`, `main`, `vinayakAS`. No secrets found in the three merged
branches (diff scan). `lakshmi-v1` adds `node_modules` in 0e06610 and deletes it in 80a6457, so those blobs are in
history; nothing under `node_modules` is tracked.

## 2. Decisions taken and why

1. **C3, one traffic mechanism (Vinayak's provider).** The planner keeps only `traffic_provider` and
   `_apply_traffic_to_plan`; in Simulation `RuntimeState.attach` swaps in a `SimProvider` that re-reads the simulator's
   windows once per plan (`runtime/sim_traffic.py`), Live restores the configured provider. Lakshmi's `_apply_traffic`
   left the planner. `services/traffic.py` **stays** because the monitor uses it for traffic-jam proposals (doc 1 said
   delete it once unused; it is still used). Her plan warning ("Traffic x2.0 … on the way to X") is kept in the new path.
2. **C1, the simulator is a separate service.** The backend has no `/api/sim/*`; the app calls the simulator at
   `sim_public_url` (new field of `GET /api/mode`) through `shared/simulatorApi.ts`; the simulator gained CORS
   (`SIM_CORS_ORIGINS`) and an optional key (`SIM_CONTROL_TOKEN` → `X-Sim-Token`, 401 otherwise). Capability `sim` =
   mode route present and the simulator answers `/health` (1 s, cached 15 s).
3. **`/api/mode` returns the contract's fields** (`clock`, `weather`, `traffic`, `ai`, `ai_wanted`, `gps`), which
   Lakshmi's version lacked (it crashed the Trip screen on 8 Dec). `clock` is null when the simulator is down.
4. **Missing endpoints implemented** (no branch had them): `GET /api/notifications`, `GET .../checkup`,
   `GET /api/push/key`, `POST /api/push/subscribe`; dispatch takes no body as the contract says, but keeps Lakshmi's
   `{now, count, reminders}` answer (contract updated). The monitor loop dispatches reminders itself, so notifications
   appear without n8n.
5. **Capabilities report truthfully:** `events`, `learning`, `discover` added; `push` only when VAPID keys and
   `pywebpush` exist (the route alone would only ever answer 503).
6. **Mode toggle switches on tap** (doc 2 section 6), replacing APP_SPEC's "always asks first".
7. **Discover is a card that opens the sheet**, not a sheet that pops up after every plan (that would interrupt the
   itinerary). Change it back if you prefer the automatic sheet.
8. **Insights renders Vinayak's real `evaluation/results.json`** (nested, not the contract's flat sections): headline
   tiles, one bar chart, flat tables, and a pointer to the report for the rest.
9. **Live tracking follows the mode** (`runtime/live_ports.py`): Vinayak's service read `RUNTIME_MODE` once, so after a
   switch it ignored the simulated traveller.
10. **Code splitting** of the non-Plan tabs to reach Lighthouse Performance 80+ (first download 182 → 103 KB gzip).
11. Pinned tools at releases at least two weeks old: fonts 5.3.0, Lighthouse 13.6.0 (npx only), wrangler 4.168.0.

## 3. What was run (final gate, 9 Dec)

Final gate (4.3), run on the finished code; one backend fix was made after it (the live-tracking 503 and the port of
one test, section 2 item 9), so the suites touching the backend were rerun after the fix.

| Check | Result |
|---|---|
| `pytest -q` | first gate run: 860 passed, 1 failed (`test_split_and_bonus.py::test_live_position_and_get_endpoints_e2e`: it switched to sim by setting `RUNTIME_MODE` mid-test, which the live service no longer reads after item 9; ported to switch through `POST /api/mode`). **After the fix: 862 passed** |
| `pytest simulator -q` | 58 passed |
| `cd app && npm run typecheck && npm run build` | 0 errors; design tokens up to date; built; `sw.js` 20 files precached |
| `npm run test:e2e` (app) | shell 13/13, flow 22/22, mock 1/1, backend 2/2, sim 2/2, pwa 8/8. After the fix: backend 2/2, sim 2/2 again |
| `npm run test:e2e:prod` | 1/1 (also after the fix) |
| dashboard | `test:unit` 41/41, `tsc` 0 errors, build ok, `test:e2e` 24/24 |
| `git ls-files \| grep -E "\.env$\|\.db$\|node_modules\|secret"` | empty |
| `git log --format='%an%n%b' integration-v2 ^origin/faiz-v2 \| sort -u` | authors: mhdfaiz, and the teammates whose merged commits are in the range (Lakshmi-krishna-vr, meenakshijeevan, Vinayak A. S.). One `Co-Authored-By: Claude Opus 5.5` line, in **Lakshmi's own commit 8ebdd90** ("T6: monitor decision score and failure handling") on `lakshmi-v1`; none in any commit made here. Not removed: that would rewrite her history (no rewrite, no force-push) |

Also run during the phases (details in PROGRESS.md): Lighthouse mobile on the built app, welcome page Performance 83,
Accessibility 100, Best practices 100; demo Plan page 88 / 100 / 100. `npm run test:e2e:prod` (production build with
`VITE_API_URL`, backend + simulator on 8000/8100): 1/1. `bash scripts/start-all.sh --demo --no-tunnel`: started both
services and printed health, capabilities and mode. Contrast of every text pair: all at least 4.5:1 after two fixes.

## 4. Not run, and why

| What | Why |
|---|---|
| Cloudflare Pages deploy, the named tunnel, DNS, public URLs (E10) | no `cloudflared`, no wrangler login, no domain on this machine |
| A real phone: install prompt, location, push delivery, the app over HTTPS | no phone; installability is checked by Chrome in `pwa.mjs` |
| `scripts/start-all.ps1` end to end | opens desktop windows; it parses cleanly and its bash twin ran |
| `scripts/deploy-pages.ps1` | needs a wrangler login |
| Supabase (`apply_orbis_schema.py`, `ITINERARY_STORE=postgres`) | writes to the shared database; your one-time step |
| Live Gemini, live weather, Google traffic | keys: `.env` has a Gemini key but no `GOOGLE_MAPS_API_KEY`; real runs cost money and were not asked for; all tests are offline by rule |
| Real web push | no VAPID keys, `pywebpush` not installed; push reports "not set up" and stays hidden |
| n8n flows | the monitor loop now covers checks and reminders without n8n |

## 5. Known problems and open contract points

- **Discover** (`GET /api/discover`), place search and import, and the v3 signals are not on any branch (A7); the app
  shows them only in the demo. The proposed shape is `DiscoverItem` in `shared/types.ts` and API_V2 section 7. Tell
  Meenakshi.
- **`evaluation/results.json` shape** differs from API_V2 section 7 (nested sections and a `trials` list). The app copes;
  settle with Vinayak whether the contract or the file changes.
- **`POST /api/mode` does not accept `ai`** (the contract said optional); no runtime AI switch exists to wire it to.
- Notifications and push subscriptions are **in memory** (lost on restart).
- A scenario runs on the simulator clock's current date: the drawer puts the clock on a trip day first, but the
  simulator's own panel does not; start scenarios from the app, or set the panel clock to a trip day first.
- The first full pytest run and one screens run were hit by the machine sleeping (2 h run, `ERR_NETWORK_IO_SUSPENDED`);
  both passed on rerun.
- `node_modules` blobs from `lakshmi-v1` stay in history (no rewrite, as instructed).

## 6. What to run next (deploy and verify)

1. Revoke the leaked OAuth secret in `lakshmi-new` history (doc 1, A3), if not done.
2. Keys in `.env` (never commit): `GEMINI_API_KEY`, `DATABASE_URL` (session pooler), a long `MONITOR_TOKEN`,
   `CORS_ORIGINS=https://orbis.<yourdomain>`, `SIM_PUBLIC_URL=https://sim.<yourdomain>`, `SIM_CORS_ORIGINS`,
   `SIM_CONTROL_TOKEN`; optional `TRAFFIC_PROVIDER=google` + `GOOGLE_MAPS_API_KEY`, VAPID keys + `pip install pywebpush`.
3. Cloudflare once (`docs/DEPLOYMENT.md` section 2):
   ```powershell
   winget install --id Cloudflare.cloudflared
   cloudflared tunnel login
   cloudflared tunnel create orbis
   # write %USERPROFILE%\.cloudflared\config.yml (api -> 8000, sim -> 8100)
   cloudflared tunnel route dns orbis api.<yourdomain>
   cloudflared tunnel route dns orbis sim.<yourdomain>
   npx wrangler@4.168.0 login
   ```
4. Database once: `python scripts/apply_orbis_schema.py`.
5. Deploy the app: `$env:VITE_API_URL = "https://api.<yourdomain>"; powershell -ExecutionPolicy Bypass -File scripts\deploy-pages.ps1`,
   then add the custom domain `orbis.<yourdomain>` in Pages.
6. Start: `powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1` (or `-Demo -NoTunnel` offline).
7. Verify on a phone: the 14 checks in `docs/DEPLOYMENT.md` section 7.

## 7. Acceptance rows (doc 1, part E)

| # | Result | Evidence |
|---|---|---|
| E1 `pytest -q` green | PASS | 862 passed (after the live fix; the first gate run had 1 failure, explained in section 3) |
| E2 typecheck and build | PASS | `npm run typecheck`: 0 errors; `npm run build`: tokens up to date, built, sw.js 20 files |
| E3 browser tests | PASS | shell 13, flow 22, mock 1, backend 2, pwa 8 (+ sim 2, prod 1) |
| E4 Live and Simulation both work | PASS (local) | Live: `flow-backend` plans and edits on the real backend (mock weather); Simulation: `flow-sim` rain at 11:00 → proposal in 2 s → accepted → version from the monitor. Real live weather not run |
| E5 simulator stopped: clear warning, no crash | PASS | `shell.mjs` (stubbed) and `flow-sim.mjs` (real simulator stopped): warning, Check again, Switch back to Live |
| E6 panel and drawer change the same world | PASS (automated) | `flow-sim.mjs`: the clock set through the simulator's own API (what its panel calls) shows in the drawer and the Trip strip. Not clicked by hand in the panel |
| E7 `?mock=1` with no backend | PASS | shell, flow and mock suites run on the Vite dev server with no backend |
| E8 Lighthouse mobile | PASS | Performance 83 (welcome) / 88 (Plan), Accessibility 100, Best practices 100; installable per Chrome in `pwa.mjs` (Lighthouse 12+ has no PWA category) |
| E9 intro once, skippable, never blocks; reduced motion | PASS | `shell.mjs` intro checks (4) |
| E10 deployed, phone, tunnel | NOT RUN | no Cloudflare login, domain, cloudflared or phone here; steps in section 6 |
| E11 no secrets or `.env` in git | PASS | `git ls-files` check empty |
| E12 commits by Faiz only, no co-author lines | FAIL as written | every commit made here: mhdfaiz, no trailers. The range also holds the teammates' merged commits (their own names), and Lakshmi's 8ebdd90 has a `Co-Authored-By` line; removing it needs a history rewrite, which was ruled out |
