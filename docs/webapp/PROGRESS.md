# integration-v2 progress log

One line per step: step | commit | what was run | result. Newest at the bottom. "not run" always says why.

## Setup (Wed 9 Dec)
- 0.1 | e4fcdea | branch integration-v2 from origin/faiz-v2 (f0857cf); copied the four plan files into docs/webapp | done. The files were in the repo root, and .gitignore (`*.md`) hid docs/webapp: added `!docs/webapp/` and `!docs/webapp/*.md`.
- 0.2 | (next commit) | brought over the uncommitted faiz-v2 work from 8-9 Dec: Trip screen falls back to the device clock when /api/mode has no clock; Notifications and Check-up hide after a 404; flow-backend "partial v2 server" check | carried as one commit. It was tested on faiz-v2 (app test:e2e all green).
- Doc vs code, noted before starting:
  - 1.5 asks for `events` and `learning` flags that docs/API_V2.md section 2 does not list: added to the contract in phase 1.
  - C1 says `sim` means "the simulator answered"; 1.5 says flags come from registered routes. Chosen: `sim` is true when /api/mode is registered AND the simulator's /health answers (short timeout, cached).
  - v2_vinayak now carries evaluation/results.json, so /api/results serves real numbers instead of 404.
- Cannot do here: no cloudflared, no wrangler login and no domain (E10 not run); .env has no GOOGLE_MAPS_API_KEY, MONITOR_TOKEN or VAPID keys (Google traffic and real push not verifiable); no phone.

## Phase 1: merge and baseline
- 1.1 | f0857cf (faiz-v2) | pip install -r requirements.txt; pytest -q; cd app && npm ci && npm run typecheck && npm run build | pytest 556 passed (129.9 s); typecheck clean; build ok (sw.js 19 files).
