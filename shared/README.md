# shared/

TypeScript source used by both front ends: the monitoring console (`dashboard/`) and the traveller app (`app/`).
It has no build step and no `package.json` of its own. Each Vite project compiles it as part of its own build.

| File | What |
|---|---|
| `types.ts` | API shapes (the contract: add fields, never rename or retype) |
| `api.ts` | `API_URL`, `httpBackend` (`EditBackend`), `PlannerError`, `ConflictError` |
| `mock.ts`, `mockData.ts`, `mockWeather.ts` | `MockBackend` and `mockRequested()` for `?mock=1`; the plan comes from `docs/examples/` |
| `groups.ts` | group trips client (`/api/trips/...`, Bearer token) and membership storage |
| `editor/` | `useEditor` hook, itinerary diff, flag and reason labels |
| `format.ts`, `colours.ts` | time, duration, money and distance formatting; category colours |
| `runtimeApi.ts` | v2 runtime client (docs/API_V2.md sections 2-7): `RuntimeApi`, `createHttpRuntime`, `httpRuntime`, `ApiError`, `parseApiError`, `navigateUrl` |
| `mockRuntime.ts` | `MockRuntime`: offline answers for every v2 endpoint, with a virtual clock, injected events and scripted scenario runs that create proposals in `MockBackend`; `ALL_FEATURES_ON` |
| `nlParse.ts` | rule-based plain-language parse used by the mock (`source: "rules"`) |
| `capabilities.ts`, `useCapabilities.ts` | which v2 features to show; `?mock=1` turns all on, any failure means all off. Pass `useCapabilities` a stable runtime object (a module constant or a `useMemo` value), or it asks again on every render |
| `tests/` | unit tests (`npm run test:unit` in `dashboard/`): bundled with esbuild and run in Node, no extra dependency |

## How a project uses it

- Import as `@shared/<file>`, for example `import { httpBackend } from "@shared/api"`.
- `vite.config.ts`: `resolve.alias["@shared"]` points at this folder, `resolve.dedupe: ["react", "react-dom"]`,
  `server.fs.allow: [".."]`.
- `tsconfig.json`: `paths: { "@shared/*": ["../shared/*"], "react": ["./node_modules/@types/react"] }` and
  `"../shared"` in `include`. The `react` entry is needed because TypeScript looks for packages next to the importing
  file, and there is no `node_modules` above `shared/`.

## Rules

- Nothing here imports from `dashboard/` or `app/`.
- Peer dependencies (installed by each project, not here): `react` 18 (only `editor/useEditor.ts` uses it).
- No React components. Components stay in each project; only hooks and pure helpers live here.
