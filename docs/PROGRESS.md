# faiz-v2 progress log

Branch `faiz-v2`, started from `origin/v1-complete` at `62498cf`. Instructions: `docs/FAIZ_V2_BUILD.md`; contract:
`docs/API_V2.md`. One line per step: step, commit, result.

## Phase 0: recon, branch, baseline (done, pushed)

- 0.1 branch from origin/v1-complete 62498cf; upstream set to origin/faiz-v2 only
- 0.2 efdba32 Add v2 contract and build instructions
- 0.3 recon (no commit)
- 0.4 baseline: pytest 535 passed; dashboard npm ci + build ok; npm run test:e2e 24/24

## Phase 1: capabilities, real-use env, serving both front ends (done, pushed)

- 1.0 ae6f084 Allow docs and production env files in git
- 1.1 c38ccf7 Add capabilities endpoint (7 tests)
- 1.2 353a8fa Add real-use and demo env scripts
- 1.3 e33ef80 Serve app at / and dashboard at /console (14 tests)
- 1.4 pytest 556 passed; dashboard build ok; test:e2e 24/24; demo backend: /api/capabilities (groups, agent true),
  /console/ plans a trip same-origin, /api/unknown gives the not_found envelope, GET /api/plan still 405.
  Not run: start-real scripts (would apply the schema), start-demo.ps1 (only the .sh ran).

Decisions (Phases 0-1):
- Capabilities use the OpenAPI path list as well as top-level routes: FastAPI 0.141 nests included routers.
- The real-use block in .env.example is commented out (python-dotenv keeps the first value of a repeated key).
- start-demo also sets RECOMMENDER_MODE=canned so it never waits on Gemini offline.
- The /api 404 envelope is the router's default (no-match) handler, so 405s and route-raised 404s are unchanged.

## Phase 2: shared/ refactor, no behaviour change (done, pushed)

- 2.1 ff8031f Move types to shared (also wires the @shared alias in dashboard vite.config.ts and tsconfig.json)
- 2.1 a9cd1e8 Move format and colour helpers to shared
- 2.1 4e8810e Move api client to shared
- 2.1 3759166 Move editor logic to shared (useEditor, diff, labels -> shared/editor/)
- 2.1 2c82d4d Move group trips client to shared (groups/api.ts -> shared/groups.ts)
- 2.1 833a39e Move mock backend to shared (mock.ts, mockData.ts, mockWeather.ts)
- 2.3 fc4fde8 Add shared folder README
- 2.5 checks: tsc + build after every move ok; npm run test:e2e 24/24; npm run test:e2e:backend 12/12 against a demo
  backend (memory, mock weather, canned, ALNS_ITERATIONS=20; stopped by pid afterwards). `shared/` imports nothing
  from dashboard/ or app/; its only package import is react (useEditor).

Not run: npm run screenshots (needs dev server and backend; e2e covers the same mock path), test:e2e:demo, a manual
click-through in a real browser window (the 24 mock browser tests cover plan, edit, delete, undo, history).

Decisions (Phase 2):
- The @shared path in dashboard/vite.config.ts is built from import.meta.url instead of node:path, because the
  dashboard has no @types/node and adding it is a new dependency.
- tsconfig maps "react" to ./node_modules/@types/react: TypeScript resolves packages next to the importing file, and
  there is no node_modules above shared/. Vite uses resolve.dedupe for the same reason.
- diff.ts and labels.ts moved with useEditor into shared/editor/ (diff is "diff helpers"; labels are the flag and
  reason copy both front ends need). Badges.tsx, a component, stays in the dashboard.
- pipeline/ stays in the dashboard (console only).
- Imports were rewritten by a script (resolve each specifier, map moved files, emit @shared/ or relative paths) and
  each move was committed separately with git mv so history follows.

## Phase 3: runtime API client and mocks for every v2 endpoint (done, pushed)

- 3.2 8448e92 Add v2 runtime types (added at the end of shared/types.ts; nothing existing changed)
- 3.1 8a26415 Add runtime API client (shared/runtimeApi.ts: one function per endpoint in API_V2.md sections 2-7,
  ApiError, parseApiError, navigateUrl)
- 3.3 21c391a Add runtime mocks and simulator (shared/mockRuntime.ts, shared/nlParse.ts; MockBackend gains
  proposeRemoval and proposalStatus)
- 3.4 80151e3 Add capabilities hook with v1 fallback (shared/capabilities.ts, shared/useCapabilities.ts)
- 3.5 ef95d1a Add shared unit tests (32 tests; npm run test:unit in dashboard/)
- 3.x 087ddd9 Document v2 runtime files in shared README
- checks: dashboard tsc clean (tests included); npm run test:unit 32/32 (a deliberately failing test was added once
  to confirm the runner exits 1, then removed); dashboard build ok; npm run test:e2e 24/24.

Not verified: the HTTP client against real v2 endpoints (none exist yet; only fake fetch in unit tests); the hook
useCapabilities in a browser (used from Phase 4).

Decisions (Phase 3):
- Test runner: no vitest/tsx added. A 60-line harness (shared/tests/harness.ts) plus dashboard/scripts/unit.mjs that
  bundles the tests with esbuild (already installed as Vite's dependency, not declared directly) and runs them in
  Node 26. Tests are type-checked by the dashboard's strict tsc.
- RuntimeApi also has dispatchReminders(token) because the contract lists the endpoint; the app will not call it.
- Mock scenario runs have no timers: each getRun advances one step (30 virtual minutes at speed 10). The event fires
  on step 2, the run finishes on step 6, so with 2 s polling a proposal appears after about 4 s. Reproducible.
- rain_at_noon goes through MockBackend's real weather + check() path. Closure, lingerer and traffic scenarios use
  the new MockBackend.proposeRemoval (drops one stop), sources monitor_closure and user_delay (traffic counts as a
  delay: the contract has no traffic source).
- Mock getPushKey answers 503 "Push notifications are not set up in demo mode." even though push is on in mock
  capabilities, because a fake VAPID key would make a real browser subscription fail. Phase 6 treats 503 as "not set
  up", per FAIZ_V2_BUILD 6.3.
- Mock getResults returns the contract's placeholder values plus placeholder: true and a note string.
- nlParse required fields (reported in missing): destination, start_date, number_of_days, budget, group_size; this
  matches the contract example (only group_size missing). Interests are free words in order of appearance (tea,
  waterfalls, ...), as in the contract. currency is set only when the text shows it (₹, Rs, INR, rupees); otherwise
  the assumption "Budget taken as rupees" is listed and currency is left out, as in the contract example.
- Capability fallback: on any failure every flag is false (the build doc's "only the v1 features" wording), and the
  reason is logged with console.warn (not swallowed).
- AppNotification.poi_id is typed string | null (the contract example has a string; reminders without a place need
  null).

## Phase 4: app/ scaffold, design tokens, shell (done, pushed)

- 4.1 8e09ba4 Scaffold traveller app with Vite and React (app/: React 18.3.1, Vite 5.4.21, TS 5.6.3 strict, same
  versions as the dashboard; dev on 5174 strict; app/.env.production has only VITE_API_URL=; app/.gitignore)
- 4.2 3f5c87a Add design tokens and generated theme (design/design-tokens.json; scripts/gen-tokens.mjs writes
  app/src/theme.css and shared/tokens.ts; the app build runs it with --check and fails if they are stale)
- 4.3 29f3635 Add app shell with tabs, mode chip and offline banner (bottom tab bar under 768 px, left rail from
  768 px; Plan, Itinerary, Trip, Group, More; hash routes; Group hidden without the groups capability; empty states;
  inline SVG icons; app/scripts/e2e-shell.mjs)
- 4.4 44e6bf1 Add web app manifest and generated icons (scripts/gen-pwa-assets.mjs: 192, 512, maskable 512,
  apple-touch 180, SVG tab icon, manifest.webmanifest with token colours)
- 4.5 17420a0 Add app shell screenshots at 390 and 1280 px (docs/screens/app-shell-390.png: Itinerary empty state
  on a phone; docs/screens/app-shell-1280.png: More screen with the left rail)
- checks:
  - app: npm run typecheck clean; npm run build ok (token check, tsc, vite); npm run test:e2e:shell 8/8:
    five tabs switch at 390 and 1280 px with 44 px tap targets and no horizontal scroll, bottom bar vs left rail,
    mode chip "Simulation · demo", empty-state action, deep link #/trip and the back button, offline banner
    (Playwright setOffline), capabilities all false (Group hidden, no chip, hidden route shows Plan), capabilities
    404 (v1 fallback), groups+mode on (Group shown, chip "Live"), manifest and every icon served; no console errors.
  - npm run dev serves http://localhost:5174/?mock=1 (200), stopped by pid.
  - demo backend (memory, mock, canned, ALNS_ITERATIONS=20, stopped by pid): / and /some/deep/link give the app
    index, /manifest.webmanifest and /icons/icon-192.png 200, /console/ the dashboard, /api/nope 404 JSON.
  - dashboard: tsc clean, build ok, test:unit 32/32, test:e2e 24/24.

Not verified: the production app in a browser against the real backend (only HTTP checks above); installability
(needs the service worker, Phase 6); a real phone; Safari/iOS; the safe-area insets on a notched screen (only
declared in CSS).

Decisions (Phase 4):
- playwright 1.55.0 added as an app devDependency (same version as the dashboard, browsers already installed) to
  run the shell checks; no second test runner.
- The mode chip is hidden until GET /api/mode answers, so it never shows a wrong word first. In mock mode it reads
  "Simulation · demo" (mode is a capability in mock); "Demo" alone only when mode is off and ?mock=1.
- Hash routing (#/plan ...), no react-router: no server config needed and the back button works. A hidden or
  unknown route shows Plan but the hash is kept, so #/group works once capabilities have loaded.
- Tab gating: only Group needs a capability (groups). Trip and More are always shown; their feature-specific parts
  are gated inside the screens in Phase 5.
- Plan tab shows a placeholder card until Phase 5.1. More shows server facts (address, where capabilities came
  from, the 12 flags); in mock mode the address reads "None: demo data on this device".
- Colours stay light only (the dashboard has no dark mode either). on-primary (#FFFFFF) was added to the tokens for
  text on primary buttons.
- The manifest is generated from the tokens together with the icons (scripts/gen-pwa-assets.mjs) so its colours
  cannot drift; orientation is portrait.

## Final status after Phases 2-4

All four phases done and pushed to origin/faiz-v2. Blocked: nothing.

Test counts at the end: pytest 556 (Phase 1; no backend file changed since, so not rerun), dashboard test:unit 32,
dashboard test:e2e 24, dashboard test:e2e:backend 12 (Phase 2), app test:e2e:shell 8.

Next, Phase 5 (screens, mobile first): 5.1 Plan form with the plain-language box and the planning progress screen;
5.2 Itinerary with map, day tabs, mobile editing via shared/editor, replacements, undo, history; 5.3 Trip with
next stop, Navigate, live position, conditions, proposals, check-up, notifications and the simulator drawer;
5.4 Group via shared/groups.ts; 5.5 More (install, permissions, mode, insights); 5.6 My trips in localStorage.

## Phase 5: screens (in progress)

- 5.0 62abaab Add delay report and plan cancel to shared client (EditBackend.reportDelay for the existing
  POST /api/itineraries/{id}/delay; planTrip(request, signal) so planning can be cancelled; mock delay; 1 unit test)
- 5.0 312f51a Add offline group trips mock (shared/mockGroups.ts, same interface as groupApi; 2 unit tests)
- 5.1 ea11e8f Add plan screen with plain-language fill and planning progress (also: app UI kit, trip state with a
  shared editor, My trips storage, services with mock/real switch; leaflet and @dnd-kit added at the dashboard's
  versions)
- 5.2 cb1fcea Add itinerary screen with map, mobile editing, replacements, undo and history
- checks after 5.2: app typecheck and build ok; test:e2e:shell 8/8; test:e2e:flow 9/9 at 390 px (plan NL fill with
  missing + assumptions, validation, progress + Cancel, plan saves to My trips; itinerary day tabs + map + totals,
  replace with suggestion + Undo, remove without replacing, move down, change duration, history preview + restore,
  409 reload dialog). The itinerary checks ran 3 times in a row without a failure after the Leaflet fix below.
  dashboard test:unit 35/35.

Decisions (Phase 5 so far):
- Mock planning waits 2.5 s (cancellable) so the progress screen can be seen and tested; it always returns the
  Munnar example, moved to start on the chosen start date (the example is dated Nov 2026 and would otherwise be a
  past, read-only trip). The demo note on the Plan screen says so. The mock group plan is moved the same way.
- Group trips work offline in ?mock=1 through MockGroupApi (the build doc allowed "else against the real backend";
  an offline mock keeps the whole flow demoable and gives the Flutter port a reference).
- Remove and Replace both remove first and then offer places for the gap (the shared editor's flow); Replace sends
  reason "other". "Leave it removed" closes the suggestions. Adding a suggestion shows Undo like other edits.
- Move to another day appends to the end of that day; reordering uses move_stop (drag handle with a 250 ms touch
  delay, plus Move up / Move down buttons).
- The 409 dialog has only "Reload" (the shared editor has no way to dismiss a conflict without reloading).
- ?mock=1 exposes window.orbisDemo.remoteEdit() (another device edits the plan) for demos and the 409 test.
- Leaflet: no fit/zoom animation and map.stop() before removal, after a "_leaflet_pos" error when the map was hidden
  during an animated fit. The map panel uses isolation: isolate so Leaflet's z-indexes stay under the tab bar.
- The map starts at 32% of the screen height on phones so the first stop is visible without scrolling.
- Mid-phase commits are not pushed; faiz-v2 is pushed when Phase 5 is complete.

Not verified yet: drag with a real finger on a phone (Playwright exercised Move up/down and the edit path; dnd-kit
drag itself was not driven); the read-only banner for a past trip (no past trip can be planned through the form).

## Phase 5: screens (done, pushed)

Commits after the 5.2 log entry:
- 5.3 3d75d8a Add trip screen with next stop, proposals, check-up, notifications and simulator
- 5.4 f769515 Add group screen: create, join by code or link, preferences, plan together
- 5.5/5.6 4920055 Add More screen with My trips, install, permissions, mode switch and insights (My trips storage
  itself came with 5.1 in app/src/state/myTrips.ts; adds getHealth to the runtime client for the server facts)
- 85e30ec Add wide-screen check to the app flow tests
- d499316 Update app shell screenshots for the real screens

Checks at the end of the phase (all run, all green):
- app: typecheck clean; build ok; test:e2e:shell 8/8; test:e2e:flow 21/21 (the whole acceptance flow at 390 px in
  ?mock=1: plan with the plain-language fill -> progress -> itinerary -> replace with a suggestion -> Undo -> history
  and restore -> trip: rain_at_noon -> proposal -> Apply -> Undo; decline with a note; running late; notifications
  and check-up -> group create and plan together, join by ?trip=CODE, wrong code -> More: My trips survives a
  reload, remove asks first, missing trip offers removal, mode switch with confirm, location sent in Live, push "not
  set up", insights placeholder; plus every screen at 1280 px). No console errors in any check.
- dashboard: tsc clean, build ok, test:unit 35/35, test:e2e 24/24.
- Backend: no file changed in Phase 5, so pytest was not rerun (556 at the end of Phase 1).

Decisions (5.3 to 5.6):
- Trip: the next stop comes from GET .../live when the server has live tracking, else from the plan and the clock
  (the simulator clock in sim mode, the device clock otherwise). Navigate opens Google Maps in a new tab.
- Trip: "Share my location" shows only when live is on and gps is not "simulator"; positions go at most once per
  8 s (app/src/pwa/geolocation.ts), foreground only, and stop when the screen closes.
- Polling (app/src/shell/usePoll.ts) runs only while the page is visible: proposals 10 s, notifications 5 s,
  simulator run 2 s, live state 15 s (the contract gives no live poll rate; 15 s is my choice), group view 10 s.
- "Check now" (POST .../check) is on the Trip screen too, as in the console.
- Proposal labels per source with a generic "Suggested change" for unknown sources.
- Running late uses the existing delay endpoint through the new EditBackend.reportDelay; minutes 15 to 120.
- Group: the share link keeps ?mock=1 in demo mode (shared inviteLink would drop it); Web Share API when the browser
  has it, else Copy. Only the organiser sees "Plan together"; other members get "Open the group plan" once it exists.
  The current group code is kept under localStorage orbis.group.current; memberships use shared saveMembership.
- Group mock: each page has its own in-memory mock, so ?mock=1 seeds a demo trip organised by "Anna" with a fixed
  code, shown on the join form, so the invite-link flow works in a fresh page.
- More: Install uses beforeinstallprompt captured at start (app/src/pwa/install.ts); iOS gets Share -> Add to Home
  Screen steps. Permissions are read without prompting and requested only on a button press. A 503 from
  GET /api/push/key reads "Push notifications are not set up on this server." (not an error). Subscribing to push
  needs the service worker and is Phase 6.
- More: the mode switch asks in an in-app dialog, then reloads the mode chip. The console link shows only when the
  app is served by the backend (VITE_API_URL empty) and not in demo mode.
- My trips: entries keep the documented shape; the last opened trip id is under orbis.trips.last. Removing only
  forgets it on this device (the dialog says so).

Known limitations / not verified:
- Mock weather: the existing MockBackend storm is on day 3, so rain_at_noon's proposal is about day 3 even though
  its notification says noon on day 1. Real behaviour depends on Lakshmi's simulator.
- Drag-to-reorder with a finger on a real phone; Playwright drove Move up/down, not the dnd-kit drag.
- The past-trip read-only banner (a past trip cannot be planned through the form).
- Everything ran against ?mock=1; none of the v2 endpoints exist on the backend yet, so the real-backend paths of
  Trip, Group (real /api/trips was tested by the dashboard in Phase 2), More and the plain-language box are untested
  in this app. The app was not run against the demo backend in this phase.
- Real phone, iOS, real install prompt, real push permission, location on a device.

## Phase 6: PWA, permissions, phones, HTTPS (done, pushed)

Commits:
- 6.1 d267b50 Add service worker with precached shell, tile cache, push handler and update prompt
- 6.2/6.3 1b00dbc Add wake lock while sharing location, web push subscribe and offline lines in the permissions centre
- 6.5 6312584 Add PWA browser checks against the backend-served build and a build:all script
- 6.4 (see git log) Add build-all scripts and phone testing guide over an HTTPS tunnel

What was built:
- app/public/sw.js, hand-written. The build runs app/scripts/sw-precache.mjs after vite, which writes the precache
  list (index.html as "/", JS, CSS, manifest, icons, Latin woff2 fonts) and a version (hash of the files) into
  dist/sw.js. Shell files are cache-first (hashed names); navigations network-first with the cached index.html when
  offline; /api, /ws, /console, /docs, /redoc, /openapi.json and /health are network only and never cached; OSM
  tiles stale-while-revalidate, capped at 200. Old orbis-shell-* caches are deleted on activate.
- Push handler shows {title, body, tag} (contract section 6); a tap focuses an open Orbis window or opens /#/trip.
- app/src/pwa/register.ts registers /sw.js only in production builds and only when supported. A new build waits
  and the app shows "A new version of Orbis is ready" with Reload (SKIP_WAITING, then one reload on controllerchange).
- app/src/pwa/wakeLock.ts: screen stays on while "Share my location" is on (Trip screen), taken again when the page
  is shown again, released when sharing stops or the screen closes.
- app/src/pwa/push.ts + More → Permissions: Allow asks for notification permission from the button, then gets the
  VAPID key, subscribes and POSTs the subscription. 503 from the key reads "Push notifications are not set up on
  this server."; no service worker (dev server) reads that push needs the installed app over HTTPS.
- Permissions centre also lists "Keep screen on" and "Offline start" with Supported / Not supported in this browser.
- scripts/build-all.ps1 and .sh, app npm script build:all, docs/PHONE_TESTING.md (tunnel, install on Android and
  iOS, permissions, manual phone checklist).

Checks (all run, all green):
- app: typecheck clean; build ok; test:e2e:shell 8/8; test:e2e:flow 21/21; new test:e2e:pwa 8/8 three runs in a row
  (backend started by the test on port 8010 with memory, mock, canned, ALNS_ITERATIONS=20, stopped by pid; port
  checked free afterwards).
- scripts\build-all.ps1 ran and built both front ends; build-all.sh passed bash -n only (not run).
- Backend: no file changed, so pytest was not rerun. Dashboard: no file changed.

Decisions:
- Precache keeps only the Latin and Latin-ext woff2 fonts; other subsets and the .woff fallbacks load from the
  network when a page needs them (keeps the install small).
- Map tiles: the Leaflet tile layer now sets crossOrigin (OSM sends Access-Control-Allow-Origin: *, checked with one
  HEAD request), so cached tiles are normal responses rather than opaque ones that Chrome counts as several MB each.
- The update prompt is in (the build doc called it optional); the first install never reloads the page.
- test:e2e:pwa uses Playwright's full Chromium in headless mode with a throw-away profile: the headless shell
  always denies notifications, and a normal Playwright context counts as incognito, where Chrome never reports an
  app installable. Both were found by running, not assumed.
- The push check sends the message with Chrome DevTools (ServiceWorker.deliverPushMessage), not a push service.

Not verified:
- Real phone, iOS, the tunnel itself (cloudflared / ngrok not run), a real install prompt, real push delivery through
  a push service (no server push endpoints exist yet, and PushManager.subscribe was never called with a real key),
  wake lock on a device (headless Chromium was not checked for it), the update prompt (no second build was served
  during a test), offline map tiles. These are the manual checklist in docs/PHONE_TESTING.md.
- Lighthouse is not installed here; the installability and offline checks were done through Chrome DevTools
  Protocol in test:e2e:pwa instead.

## Phase 7: tests, screenshots, blueprint docs (done, pushed)

Commits:
- 7609230 Keep the demo plan's start date across reloads in mock mode. Note: the three test-file renames
  (app/scripts/e2e-*.mjs -> app/tests/) were already staged and landed in this commit instead of the next one, so
  this commit alone has package.json pointing at the old paths; 686bc7b fixes that. Left as is (no history rewrite).
- 686bc7b Move app browser tests to app/tests and add mock and backend journey tests
- d5ab31e Remove app shell screenshots replaced by the per-state set
- 4317a01 Start each tab at the top of the page
- e74cfa2 Add screenshot script and per-state screenshots at 390 and 1280 px
- 19cfb93 Add APP_SPEC.md, the screen spec and Flutter blueprint
- 389b13c Add repo layout and run section to README and finalise RUNNING and PHONE_TESTING

What was built:
- app/tests/: helpers.mjs (runner, fixed clock, grey map tiles, backend starter), flow-mock.mjs (one journey in
  ?mock=1), flow-backend.mjs (the journey against the real backend in demo settings, on the backend-served build;
  skips with exit 0 when the build is missing or the backend cannot start), screenshots.mjs, and the moved shell.mjs,
  screens-mock.mjs (was e2e-flow) and pwa.mjs. npm scripts: test:e2e:mock, test:e2e:backend, screens, and test:e2e
  (all of them; builds first for the backend and PWA tests). Same Playwright 1.55 library, no test runner added.
- The all-features-off check in shell.mjs now also asserts no plain-language box, simulator, mode switch, push row or
  insights.
- docs/screens/: 20 states x 2 widths (390 x 844 and 1280 x 800): plan form, plain-language filled, planning, itinerary,
  stop menu, remove with replacements, history, read-only past trip, trip, proposal, simulator, running late, group
  start, group members, more, more permissions, empty itinerary, empty trip, offline, error. The old
  app-shell-*.png were removed (shell.mjs now writes its pictures to the git-ignored app/screenshots/).
- docs/APP_SPEC.md: navigation map, capability gates, error handling, every screen (purpose, screenshots, data and
  actions with endpoints, states, copy, rules), storage keys, demo mode, PWA, a must-match checklist and the
  acceptance suite.
- README "Repo layout and how to run"; RUNNING.md gets a Front ends section and the console address;
  PHONE_TESTING.md points at the moved tests.

Bugs found by the new tests and fixed:
- Mock mode: a reload rebuilt the example from tomorrow, so a planned trip lost its dates (day chips said January,
  header said December). The start date of the last mock plan is now kept under orbis.mock.start (mock only).
- Switching tabs kept the previous screen's scroll position (found as screenshot noise). Each tab now starts at the
  top.

Checks (all run, all green):
- pytest -q: 556 passed (no backend file changed since Phase 1).
- shared has no tsconfig of its own; it is type-checked as part of both app and dashboard (both include ../shared).
- app: typecheck clean, build ok, test:e2e:shell 8/8, test:e2e:flow 21/21, test:e2e:mock 1/1 (passed twice),
  test:e2e:backend 1/1, test:e2e:pwa 8/8 (one npm run test:e2e run, ports checked free afterwards).
- dashboard: tsc clean, build ok, test:unit 35/35, test:e2e 24/24.
- Screenshots: two runs compared pixel by pixel; 38 of 40 identical, two differ by 43 and 6 pixels (sub-pixel text).

Decisions:
- The doc's spec names (flow-mock.spec, flow-backend.spec) became .mjs scripts in app/tests/, like the rest of the
  repo's Playwright checks, so no second test runner is added.
- flow-backend runs on the built app served by the backend (same origin) instead of the dev server, because the
  backend's default CORS list does not include the test port. It needs npm run build first (test:e2e does it).
- In the remove-with-replacement journey, Undo takes the replacement out; the removal is its own version and is
  brought back by restoring version 1. The tests assert that behaviour.
- The plain-language box is checked hidden in the backend journey because the backend has no nl_parse yet.

Definition of done (this branch):
- [x] pytest green; capabilities and static-serving tests included.
- [x] tsc clean in shared (via app and dashboard), dashboard, app; both production builds succeed.
- [x] Backend serves app at /, console at /console/, API at /api, one port.
- [x] /api/capabilities works and the app hides what is missing.
- [x] ?mock=1 demos every feature offline; flows pass in Playwright.
- [x] Real-use env documented and scripts exist; demo scripts exist.
- [x] PWA installable (Chrome DevTools check); SW never caches /api; permissions only on a button press.
- [x] APP_SPEC.md, screenshots, RUNNING.md, PHONE_TESTING.md exist.
- [x] No secrets or runtime files committed; every commit authored by mhdfaiz with no trailers.
- [x] Not verified, listed below.

Not verified:
- Real phone, iOS, a real install prompt, push delivery through a push service, location and wake lock on a device,
  drag-to-reorder with a finger, offline map tiles, the HTTPS tunnel.
- Supabase connection (start-real was never run; no schema apply), live Gemini and live weather in this branch, the
  Google traffic key (Vinayak's provider is not wired in yet).
- The v2 endpoints of Lakshmi, Vinayak and Meenakshi against this app (none is merged here yet).

## Phase 8 — trial integration (2026-12-08)

Nothing new is merged into v1-integration (head d5864a5 is already in faiz-v2), so faiz-v2 is unchanged. Instead, a
local trial branch `p8-trial` in the worktree `../Orbis-p8` merges, in order: feature/ex-meenakshi-merge-parser (PR #12),
feature/ex-meenakshi-data (#13), feature/ex-meenakshi-mcp (#14), v2_vinayak, lakshmi-v1. Not pushed.

- Merges: the first four are clean. lakshmi-v1 conflicts in .env.example and backend/app/main.py (both sides kept).
- Secrets scan of all five: none. lakshmi-v1 adds node_modules in 0e06610 and removes it in 80a6457, so merging it
  carries those blobs into history.
- pytest: 798 passed, 2 failed (was 556). test_capabilities expects mode off (it is now on: expected, our test to update).
  test_data_check reads data/munnar_pois.generated.json, which is not in the repo (Meenakshi's test).
- Capabilities now on: mode, reminders, nl_parse, results. Still off: sim, live, push, checkup, split, traffic_google.
- Console (dashboard) test:e2e:backend 12/12 against the merged backend.
- App test:e2e:backend FAILS: TypeError reading `slice` of undefined (Trip screen reads mode.clock) and 404s from
  /api/notifications.

Differences from docs/API_V2.md (not patched; the mocks already match the contract):
- Lakshmi, mode (section 3): GET/POST /api/mode returns {mode, modes, sim_url, sim_reachable, warning?}; the contract's
  clock, weather, traffic, ai, ai_wanted, gps are missing. Switching to sim works; with the simulator down,
  POST /check answers 503.
- Lakshmi, sim (section 4): built as a separate service (uvicorn simulator.server:app --port 8100) with /sim/control/*,
  not /api/sim/*; no runs (start, pause, resume, stop, poll). Acceptance idea works: rain injected via
  /sim/control/weather in sim mode gives a monitor_rain proposal from POST /check.
- Lakshmi, reminders (section 6): dispatch needs a JSON body ({"itinerary_ids": [...]}; contract: no body) and returns
  {now, count, reminders} with {kind, key, day, poi_id, name, at, leave_by, arrive_at, message}, not a list of
  notifications {id, at, kind, title, body, severity, poi_id, sim}. Sent-once works (second call returns 0).
  /api/notifications, /api/push/key, /api/push/subscribe and /checkup do not exist.
- Meenakshi, parse (section 7): acceptance passes. Differences: "waterfalls" comes back as interest "nature";
  assumptions is empty when the year and rupees are filled in; missing lists start_date and budget.
- Meenakshi, results: matches (404 "No evaluation results yet." with no evaluation/results.json).
- Vinayak: no /position or /split route. backend/app/traffic/providers.py is not imported anywhere and reads no
  TRAFFIC_PROVIDER or GOOGLE_MAPS_API_KEY.

### Hardening for partial teammate features (2026-12-09)

The app now survives the shapes found in the trial merge, without changing the contract or the mocks:
- Trip screen: a /api/mode answer without a usable clock falls back to the device clock (was: TypeError, screen crash);
  missing section 3 fields are logged once as a warning.
- Notifications and Check-up cards: a 404 or a non-list answer hides the card for the rest of the page load and stops
  the polling (was: a 404 every 5 s and an empty card).
- New check in app/tests/flow-backend.mjs: "partial v2 server" (stubs those answers over the real backend).
- APP_SPEC.md section 2 and the must-match checklist describe the rule for the Flutter port.

Checks: npm run test:e2e (app) all green: shell 8/8, screens 21/21, mock journey 1/1, backend 2/2, PWA 8/8; build
(includes tsc) clean. On the p8-trial merge (Lakshmi's real backend) the Trip screen no longer crashes; the backend
journey still sees browser-logged 404s for /api/notifications (one per page load, the endpoint is missing) and
/api/results (the contract's own "No evaluation results yet."), to settle during integration.
No backend, dashboard or shared file changed.
