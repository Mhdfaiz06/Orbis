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
