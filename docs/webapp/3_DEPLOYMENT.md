# Orbis: deployment on Cloudflare (for the 18 Dec demo)

Goal: a public HTTPS address anyone at the exhibition can open on a phone, with the app, the backend, the simulator and a Live/Simulation toggle all working. Modelled on your RICK setup (Supabase plus Cloudflare). I do not have the RICK repo or its Cloudflare settings, so reuse the same Cloudflare account and domain, and where this file says `<yourdomain>` put the domain you used for RICK. Commands are PowerShell (Windows).

---

## 1. Shape of the deployment

```
Phone / laptop browser
        |
        v
Cloudflare Pages   orbis.<yourdomain>      static app (app/dist), PWA, intro, all screens
        |  fetch (HTTPS, CORS)
        v
Cloudflare Tunnel  api.<yourdomain>   --->  FastAPI backend       localhost:8000
                   sim.<yourdomain>   --->  Simulator service     localhost:8100  (panel + control API)
                                              |
Supabase (Postgres)  <--- backend (itineraries, events)     Gemini, Open-Meteo, Google (server side only)
```

Why this shape:
- **Pages** is free, global and stays up even if your laptop sleeps (the app shell loads, shows "server not reachable" cleanly).
- **Tunnel** exposes the laptop or a VM without opening ports and gives HTTPS, which phones need for location, install and notifications.
- The backend and simulator stay private programs; only the tunnel reaches them.

Two simpler or sturdier variants (same files work for both):
- **Single address:** the backend already serves the built app at `/`. Run only one tunnel to `:8000` and use `VITE_API_URL=` (empty). Fewest moving parts; this is what `docs/PHONE_TESTING.md` describes. Use it as the fallback.
- **Always on:** run backend and simulator on a small cloud VM (Fly.io, a VPS, any Linux box) and run the same tunnel there. Then the demo does not depend on your laptop or the venue's Wi-Fi uplink beyond the visitor's phone.

## 2. One-time Cloudflare setup (about 30 minutes)

1. Domain is on Cloudflare (as for RICK). Pick three names: `orbis` (app), `api`, `sim`.
2. Install the tunnel tool: `winget install --id Cloudflare.cloudflared`.
3. Log in: `cloudflared tunnel login` (choose the zone).
4. Create the tunnel: `cloudflared tunnel create orbis`. Note the tunnel id and the credentials file path it prints.
5. Config file `%USERPROFILE%\.cloudflared\config.yml`:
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
6. DNS routes: 
```powershell
cloudflared tunnel route dns orbis api.<yourdomain>
cloudflared tunnel route dns orbis sim.<yourdomain>
```
7. Pages project (the app): `npx wrangler login`, then the first deploy in section 4 creates `orbis-app`. Add the custom domain `orbis.<yourdomain>` under Pages, Custom domains.

Keep the credentials JSON out of git (it lives in your user folder, not the repo).

## 3. Backend and simulator settings

Backend `.env` (real use; copy from `.env.example`, never commit):
```
ITINERARY_STORE=postgres
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/postgres      # Supabase session pooler
WEATHER_MODE=live
RECOMMENDER_MODE=live
RECOMMENDER_FALLBACK=canned
GEMINI_API_KEY=...
GOOGLE_MAPS_API_KEY=...
CORS_ORIGINS=https://orbis.<yourdomain>
MONITOR_TOKEN=<long random string>
ORBIS_TIMEZONE=Asia/Kolkata
RUNTIME_MODE=live
SIM_URL=http://localhost:8100                  # backend to simulator, local
SIM_PUBLIC_URL=https://sim.<yourdomain>        # what the browser should call (returned by GET /api/mode)
MONITOR_AUTORUN=true
MONITOR_INTERVAL_S=60
```
Simulator environment (set in the terminal that starts it):
```
SIM_BACKEND_URL=http://localhost:8000
SIM_CORS_ORIGINS=https://orbis.<yourdomain>
SIM_CONTROL_TOKEN=<another long random string>   # required header X-Sim-Token on /sim/control/*
```
`SIM_PUBLIC_URL`, `SIM_CORS_ORIGINS` and `SIM_CONTROL_TOKEN` do not exist yet; phase 2 of the prompt adds them.

Apply the database tables once: `python scripts/apply_orbis_schema.py` (creates `orbis_*` tables, drops nothing, does not print the URL). On Lakshmi's branch it also applies the events and learning tables (`backend/app/events/schema_learning.sql`); the prompt checks the merge kept that. Check `GET https://api.<yourdomain>/api/health`: `itinerary_store` must say `postgres`, not `memory_fallback`.

## 4. Deploying the app to Pages

Build from the repo root because the app imports `../shared` and `../scripts/gen-tokens.mjs`:
```powershell
cd app
$env:VITE_API_URL = "https://api.<yourdomain>"
npm ci
npm run build                 # token check, typecheck, vite build, service-worker precache
cd ..
npx wrangler pages deploy app/dist --project-name orbis-app --branch main
```
`VITE_API_URL` is baked in at build time; rebuild if the API address changes.

Files to add (the prompt creates them):
- `app/public/_headers`:
```
/sw.js
  Cache-Control: no-cache
/index.html
  Cache-Control: no-cache
/assets/*
  Cache-Control: public, max-age=31536000, immutable
```
- `wrangler.toml` at the repo root: `name = "orbis-app"`, `pages_build_output_dir = "app/dist"`, `compatibility_date = "2026-12-01"`.
- No `_redirects` is needed: the app uses hash routes (`#/plan`), so Pages serves `index.html` for everything.
- Optional Git deploy instead: connect the repo in the Pages dashboard, root directory = repo root, build command `cd app && npm ci && npm run build`, output `app/dist`, environment variable `VITE_API_URL`. Prefer the CLI deploy above for the demo; it is reproducible and you control the moment.

Single-address variant: skip Pages, run `bash scripts/build-all.sh` (or the `.ps1`), start the backend, and tunnel `http://localhost:8000`; leave `VITE_API_URL` empty.

## 5. Start everything (each time)

Three terminals from the repo root:
```powershell
# 1 backend (real use)
powershell -ExecutionPolicy Bypass -File scripts\start-real.ps1
# 2 simulator
python -m uvicorn simulator.server:app --host 0.0.0.0 --port 8100
# 3 tunnel
cloudflared tunnel run orbis
```
The prompt adds `scripts\start-all.ps1` that starts the three and prints the health check results. To keep the tunnel running across reboots on a VM: `cloudflared service install`.

Offline fallback (no internet, no Supabase, no Gemini): `scripts\start-demo.ps1` plus the simulator, and open `http://localhost:8000/` on the laptop (or `http://<laptop-ip>:8000` for devices on the same Wi-Fi; location and install need HTTPS, so use a tunnel or the laptop itself). Rehearse this once.

Quick throwaway tunnel if the named tunnel fails: `cloudflared tunnel --url http://localhost:8000` prints a `trycloudflare.com` address that serves the whole app from the backend (single-address variant). It changes on every start.

## 6. Security (do not skip)

- The simulator can change the demo world for everyone, and anyone with the address could do it. Protect it: `SIM_CONTROL_TOKEN` is required on every `/sim/control/*` call. The panel and the in-app drawer ask for the key once (saved on that device only). Share the key only with the team. Read endpoints stay open because the backend reads them.
- Optional extra: put the panel page `sim.<yourdomain>/` behind Cloudflare Access (Zero Trust, free tier, email one-time code). Do not put Access in front of `/sim/*` API paths the app calls, or the browser calls will be blocked; protect only the root page.
- Cloudflare WAF rate limit on `api.<yourdomain>/api/plan` (it calls Gemini and Google): for example 20 requests per minute per IP.
- Secrets only in `.env` and the terminal, never in the repo or in Pages variables. The only Pages variable is `VITE_API_URL`, which is public by design.
- `CORS_ORIGINS` lists only the real app origin(s); no `*`.
- `MONITOR_TOKEN` must be set on the server in real use; the `/api/monitor/tick`, learning run and reminders dispatch endpoints require it.
- Restrict the Google key (HTTP referrer is not usable server-side; restrict by API: Places and Routes only) and set a daily quota and budget alert in Google Cloud.
- Rotate anything that was ever pasted in chat. The OAuth client secret in `lakshmi-new` history must already be revoked (guide 1, A3).

## 7. Cost
Cloudflare Pages, Tunnel and the free Access tier: free. Supabase free tier: enough. Gemini, Google Places and Routes: pay per use; with the quotas above a demo is cents. The offline demo mode costs nothing.

## 8. Verify (do each, tick it)

| # | Check | Expect |
|---|---|---|
| 1 | Open `https://api.<yourdomain>/api/health` | `status: ok`, `itinerary_store: postgres` |
| 2 | Open `https://api.<yourdomain>/api/capabilities` | the features flags; `mode` and `sim` true |
| 3 | Open `https://sim.<yourdomain>/` | the panel asks for the key, then shows the world |
| 4 | Open `https://orbis.<yourdomain>` on a phone | intro plays once, Plan screen loads |
| 5 | Add to home screen (install) | installs with the Orbis icon, opens full screen |
| 6 | Plan a Munnar trip | plan appears with a map |
| 7 | Toggle to Simulation | orange state, simulated clock shows |
| 8 | In the in-app simulator add rain at 11:00 | within one minute Trip shows a suggested change |
| 9 | Accept it | itinerary updates; history shows the change |
| 10 | In the simulator panel on a laptop, move the clock | the phone's simulated time follows |
| 11 | Stop the simulator, toggle again | clear warning, no crash |
| 12 | Toggle to Live | sage state, real clock |
| 13 | Turn off the laptop's Wi-Fi | the app opens, shows the offline bar and saved trips |
| 14 | `git grep -nE "AIza|postgresql://|GEMINI"` on the repo | no secrets |

## 9. Exhibition-day runbook

**Day before (Thu 17 Dec):** full run of section 8 on two phones; pre-plan the demo trip and record it with `RECOMMENDER_RECORD_DIR` so it can replay with no network; charge the laptop; install the app on the demo phone; print a card with the three addresses and the simulator key; rehearse the offline fallback.

**Morning:** plug in power; start the three terminals; run `scripts\start-all.ps1` check; open the app on the demo phone; confirm the toggle both ways; reset the simulator world.

**Demo script (under two minutes):** plan a Munnar trip; switch to Simulation; start the clock at 60x; add rain at 11:00; show the suggested change and its reason; accept it; jam a road; show the new travel times; switch back to Live and show real weather.

**If something fails:**
| Symptom | Do |
|---|---|
| App loads, "server not reachable" | check terminal 1 and 3; restart the tunnel; fall back to the single-address quick tunnel |
| No internet at the venue | `start-demo.ps1`, open `http://localhost:8000/` on the laptop and demo from it |
| Proposals do not appear in Simulation | check `GET /api/monitor/status` (is it running?), and that the simulator answers; switch mode off and on |
| Gemini slow or down | the app falls back to canned ranking; replay the recorded trip |
| Phone cannot install | it needs HTTPS and a first visit online; use the laptop |

## 10. Files the prompt will create or edit for deployment
`wrangler.toml`, `app/public/_headers`, `scripts/start-all.ps1` and `.sh`, `scripts/deploy-pages.ps1`, `docs/DEPLOYMENT.md` (this file, trimmed), `.env.example` (new variables), backend `SIM_PUBLIC_URL` in `GET /api/mode`, simulator CORS and `SIM_CONTROL_TOKEN`, the in-app key prompt.
