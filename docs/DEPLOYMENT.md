# Orbis deployment (Cloudflare Pages + Tunnel) and exhibition runbook

Trimmed from `docs/webapp/3_DEPLOYMENT.md` and corrected against what is built on `integration-v2`. Commands are
PowerShell (Windows). `<yourdomain>` is the Cloudflare domain (the one used for RICK). Nothing here has been run
against Cloudflare from this repo yet: the login, the domain and the keys are yours (see "Not verified" at the end).

## 1. Shape

```
Phone / laptop  ──►  Cloudflare Pages   https://orbis.<yourdomain>   app/dist (PWA)
                         │ fetch (HTTPS, CORS)
                         ├──►  Tunnel  https://api.<yourdomain>  ──►  backend    localhost:8000  (API, /console/)
                         └──►  Tunnel  https://sim.<yourdomain>  ──►  simulator  localhost:8100  (panel + /sim/*)
backend ──► Supabase Postgres, Gemini, Open-Meteo, Google (server side only)
```

The browser talks to **two** servers besides Pages: the API, and the simulator directly (the backend has no
`/api/sim/*`; the app reads the simulator address from `GET /api/mode` → `sim_public_url`). So **both** must allow the
Pages origin: the backend's `CORS_ORIGINS` and the simulator's `SIM_CORS_ORIGINS`.

Fallback with fewer moving parts (single address): build with `VITE_API_URL` empty, let the backend serve the app at
`/` and tunnel only `:8000` (a quick tunnel is enough). The simulator drawer then needs `SIM_PUBLIC_URL` to be a
second tunnel or the laptop itself; without it, Simulation still works from the simulator's own panel on the laptop.

## 2. One-time Cloudflare setup

1. `winget install --id Cloudflare.cloudflared`
2. `cloudflared tunnel login` (choose the zone), then `cloudflared tunnel create orbis` (note the id and credentials file)
3. `%USERPROFILE%\.cloudflared\config.yml` (keep the credentials JSON out of the repo):
   ```yaml
   tunnel: <TUNNEL-ID>
   credentials-file: C:\Users\<you>\.cloudflared\<TUNNEL-ID>.json
   ingress:
     - hostname: api.<yourdomain>
       service: http://localhost:8000
     - hostname: sim.<yourdomain>
       service: http://localhost:8100
     - service: http_status:404
   ```
4. `cloudflared tunnel route dns orbis api.<yourdomain>` and `cloudflared tunnel route dns orbis sim.<yourdomain>`
5. `npx wrangler@4.168.0 login`. The first deploy (section 4) creates the Pages project `orbis-app`; then add the custom
   domain `orbis.<yourdomain>` under Pages, Custom domains.

## 3. Settings (`.env`, never committed; `.env.example` lists every name)

Backend:
```
ITINERARY_STORE=postgres
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/postgres     # Supabase session pooler
WEATHER_MODE=live
RECOMMENDER_MODE=live
RECOMMENDER_FALLBACK=canned
GEMINI_API_KEY=...
CORS_ORIGINS=https://orbis.<yourdomain>
MONITOR_TOKEN=<long random>
ORBIS_TIMEZONE=Asia/Kolkata
RUNTIME_MODE=live
SIM_URL=http://localhost:8100
SIM_PUBLIC_URL=https://sim.<yourdomain>
MONITOR_AUTORUN=true
MONITOR_INTERVAL_S=60
# optional
TRAFFIC_PROVIDER=google
GOOGLE_MAPS_API_KEY=...                       # Routes API; server side only
VAPID_PUBLIC_KEY=... / VAPID_PRIVATE_KEY=...  # web push; also `pip install pywebpush`
```
Simulator (it does not read `.env` itself; `scripts\start-all.ps1` passes it the `SIM_*` lines from `.env`):
```
SIM_BACKEND_URL=http://localhost:8000
SIM_CORS_ORIGINS=https://orbis.<yourdomain>
SIM_CONTROL_TOKEN=<another long random>      # required header X-Sim-Token on /sim/control/*
```
Database tables, once: `python scripts/apply_orbis_schema.py` (applies `schema_orbis.sql`, the events/learning
schema and `fetch_engine/schema.sql`: `fetched_pois`, `orbis_place_signals`, `orbis_place_season`; drops nothing, never prints the URL; `start-real.ps1` runs it too when Postgres is configured). Then
`GET /api/health` must say `itinerary_store: postgres`, not `memory_fallback`.

What turns on by itself (`GET /api/capabilities`): `mode` always; `sim` when the simulator answers the backend;
`push` only with VAPID keys and `pywebpush`; `traffic_google` only with `TRAFFIC_PROVIDER=google` and the key;
`discover` stays off until Meenakshi's `/api/discover` exists.

## 4. Deploy the app to Pages

```powershell
$env:VITE_API_URL = "https://api.<yourdomain>"
powershell -ExecutionPolicy Bypass -File scripts\deploy-pages.ps1      # npm ci, build (token check, tsc, vite, sw), wrangler pages deploy
```
`VITE_API_URL` is baked in at build time; rebuild when the API address changes. `wrangler.toml` names the project
(`orbis-app`, output `app/dist`). `app/public/_headers` keeps `sw.js`, `index.html` and the manifest uncached and the
hashed `assets/*` cached for a year. Hash routes (`#/plan`) mean no `_redirects` is needed.

## 5. Start everything (each time)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1            # real use: backend, simulator, named tunnel
powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1 -Demo      # offline demo settings
powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1 -QuickTunnel   # throwaway trycloudflare.com address (single address)
```
It opens one window per program and prints `/api/health`, `/api/capabilities` and `/api/mode`. Bash: `bash scripts/start-all.sh [--demo] [--no-tunnel] [--quick-tunnel]` (logs in `logs/`).
Offline fallback (no internet): `start-all.ps1 -Demo -NoTunnel`, then open `http://localhost:8000/` on the laptop.

### n8n weather: a demo feature, mock weather only

The n8n weather webhook (`monitor/n8n/orbis_weather_webhook.json`) is for the **demo**, not for real use:
- It needs `WEATHER_MODE=mock` on the backend. The agent writes n8n's rain into the *mock* forecast the monitor reads.
- In mock mode the app's **weather chip shows mock weather**: `/api/weather` answers `MOCK_WEATHER` (default `clear`)
  for every place and hour. It does not show the rain n8n reported; the rain shows as the monitor's proposal banner.
  Do not run mock mode on a server travellers use for live weather.
- With `WEATHER_MODE=live` (real use, section 3) the backend skips the n8n sync without calling n8n (the sync thread
  does not start) because the monitor already reads the same Open-Meteo forecast cells itself. Leave
  `N8N_WEBHOOK_URL` unset there.

Setup for the demo (details in `monitor/n8n/README.md`, "Weather webhook setup"). **No tunnel is needed for n8n**: the
backend calls n8n Cloud, n8n never calls the backend.
1. Import `monitor/n8n/orbis_weather_webhook.json` into n8n Cloud and give its "From backend" node a Header Auth
   credential: header `X-Monitor-Token`, value = the backend's `MONITOR_TOKEN`.
2. **Activate** the workflow, then copy the Webhook node's **Production URL** (not the Test URL).
3. Backend `.env`: `WEATHER_MODE=mock`, `MONITOR_TOKEN=<same value>`, `N8N_WEBHOOK_URL=<Production URL>`,
   optionally `N8N_SYNC_MINUTES=30`. Restart; check with `POST /api/monitor/n8n-sync` (header `X-Monitor-Token`).

## 6. Security

- `SIM_CONTROL_TOKEN` set in real use; the app's drawer and the simulator panel ask for the key once and keep it on
  that device (`orbis.sim.key`). Read endpoints stay open (the backend reads them).
- Optional: Cloudflare Access (email one-time code) on the panel page `sim.<yourdomain>/` only, never on `/sim/*`.
- WAF rate limit on `api.<yourdomain>/api/plan` (for example 20 per minute per IP).
- Secrets only in `.env` and the terminal; the only Pages variable is `VITE_API_URL` (public).
- `CORS_ORIGINS` and `SIM_CORS_ORIGINS` list only the real app origin(s), never `*`.
- `MONITOR_TOKEN` set: `/api/monitor/tick`, `/api/monitor/n8n-sync`, the agent's outside reports
  (`/api/agent/environmental-update`, `/environmental-update`), learning run and reminders dispatch need it (503
  without it on the server, 401 when missing or wrong). Travellers report their own stop closed through
  `/api/itineraries/{id}/report-closure`, which needs no token and takes only that trip's stops.
- Google key restricted to Routes/Places with a daily quota and budget alert. Rotate anything ever pasted in chat; the
  OAuth secret in `lakshmi-new` history must be revoked.

## 7. Verify (tick each on the day)

| # | Check | Expect |
|---|---|---|
| 1 | `https://api.<yourdomain>/api/health` | `status: ok`, `itinerary_store: postgres` |
| 2 | `https://api.<yourdomain>/api/capabilities` | `mode` and `sim` true |
| 3 | `https://sim.<yourdomain>/` | the panel; a control asks for the key |
| 4 | `https://orbis.<yourdomain>` on a phone | splash once, welcome on the first visit, then Plan |
| 5 | Add to home screen | Orbis icon (ring and dot), opens full screen |
| 6 | Plan a Munnar trip | itinerary with a map |
| 7 | Top bar: Simulation | orange pill and line; Trip shows "Simulated time" |
| 8 | Trip → Simulator → Rain 11:00–14:00 on a trip day (jump the clock to that day first) | a suggested change within a minute |
| 9 | Apply | the itinerary changes; History shows a version from the monitor |
| 10 | Move the clock in the simulator panel on a laptop | the phone's simulated time follows (within 3 s) |
| 11 | Stop the simulator, switch to Simulation | the orange warning with Check again / Switch back to Live; no crash |
| 12 | Switch to Live | sage pill, real clock |
| 13 | Laptop Wi-Fi off | the app opens from cache with the offline bar and saved trips |
| 14 | `git grep -nE "AIza|postgresql://[^U]|GEMINI_API_KEY=."` | nothing |

## 8. Exhibition-day runbook

Day before: run section 7 on two phones; pre-plan the demo trip (optionally record it with `RECOMMENDER_RECORD_DIR`);
install the app on the demo phone; print a card with the three addresses and the simulator key; rehearse the offline
fallback once.

Morning: power in; `scripts\start-all.ps1`; check its printout; open the app on the demo phone; toggle both ways;
reset the simulator world (drawer → Reset world).

Demo (under two minutes): plan a Munnar trip → Simulation → in the drawer jump to day 1 09:00 and pick 60x → Rain
11:00–14:00 → show the suggested change and its reason → Apply → Traffic jam → show the new travel times → back to Live.

| Symptom | Do |
|---|---|
| App loads, "server not reachable" | check the backend and tunnel windows; restart the tunnel; fall back to `-QuickTunnel` |
| No internet | `start-all.ps1 -Demo -NoTunnel`, demo on the laptop at `http://localhost:8000/` |
| No proposal in Simulation | the drawer's monitor line ("last ran …"); is the clock on a trip day before the affected stops? toggle the mode off and on |
| Drawer says the simulator needs its key | enter `SIM_CONTROL_TOKEN` under Simulator key |
| Gemini slow or down | canned ranking takes over (`RECOMMENDER_FALLBACK=canned`) |
| Phone cannot install | needs HTTPS and one online visit; use the laptop |

## Not verified from this repo

Cloudflare login, tunnel and DNS, a Pages deploy, the public URLs, a real phone (install, location, push), Supabase
in real use, Google traffic. The local equivalents are tested: `app/tests/flow-sim.mjs` (backend + simulator +
Simulation flow), `pwa.mjs` (installable, service worker, offline), and the production build check in
`docs/webapp/PROGRESS.md` (phase 4).
