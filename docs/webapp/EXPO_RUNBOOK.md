# Expo runbook (Sat 19 Dec 2026)

## 0. Before anything
- Fallback at any point: in the demo folder `git checkout expo-safe` (319f8fb), rebuild the app (`npm --prefix app run build`), restart with `scripts\start-all.ps1`.
- The new work is on branch `expo-ux-v1` (worktree `C:\Project\orbis-expo`). Merge into the demo folder only if the rehearsal below passed.

## 1. Data files (git-ignored, copy once)
The backend serves places from `data/<region>_pois.json`. Copy from the worktree to the demo folder:
`data/*_pois.json` (14 districts + munnar, thekkady, alleppey, kochi, varkala) and `data/pace_calibration.json` (tracked).
Rebuild any of them: `python scripts/ingest_districts.py --only <district>` (resumes from `data/raw/`), counts: `--report`.

## 2. Start order (demo folder, PowerShell, repo root)
1. `netstat -ano | findstr :8000` and `:8100`: stop old processes (`taskkill /PID <pid> /F`).
2. `npm --prefix app run build` (the backend serves app/dist at `/app/` and `/`).
3. `powershell -ExecutionPolicy Bypass -File scripts\start-all.ps1` (add `-Demo` for the offline demo; a quick tunnel gives a NEW address).
4. Check: `http://localhost:8000/api/health` is ok, `/api/regions` lists 19 regions, `/api/plan/pace-profiles` has 3 paces.
5. Phone: open the tunnel address, Launch page shows; Plan a trip works.

## 3. Demo script (5 minutes)
1. Launch page: "Plan a trip".
2. Where: tap Munnar (or a district, e.g. Ernakulam: about 9 s to plan).
3. Who: 2 adults + 1 elder + 1 child (glyphs pop), Family: suggestions appear, tap "Relaxed pace".
4. Days: Add a break (two windows); the "About N stops fit" line changes.
5. Interests: Nature + Devotional, slider 70 / 30: the Mix bar says "About 7 of 10 stops ...".
6. Pace, Extras, "See my plan": preview with Why chips; move a stop up; tap a time and set an arrival; remove with Undo.
7. Proceed: the map; open the sheet: mini-map; drag it; expand: full-screen map, dock hides after 3 s, grab pill.
8. Simulation: Trip tab, simulator drawer, rain over the first stop: proposal in about 10 s, Apply.

## 4. If something breaks
| Symptom | Do |
|---|---|
| Plan takes > 30 s or fails | pick Munnar (smallest); check the backend window for errors |
| Phone shows the old app | reload twice (service worker), or open in a private tab |
| Simulator not reachable warning | start it again (start-all window) or "Switch back to Live" |
| Anything else | `git checkout expo-safe`, rebuild, restart (section 0) |

## 5. Known limits to say out loud
One district per trip; place data from OpenStreetMap (mostly worship sites, few opening hours); crowd data estimated by kind of place; a day can come out thin with very narrow choices (the plan says so).

## 6. Public https address (installable PWA) - Tailscale Funnel
Quick tunnels (trycloudflare) stopped publishing addresses on 18-19 Dec, so the https route is Tailscale Funnel.
- Phone: `https://faizideapad.tail86dd42.ts.net/` (stable name; Add to Home screen installs the PWA). Hotspot fallback stays `http://<laptop-ip>:8000`.
- Chain: Funnel (443) -> `scripts/https_proxy.py` on 127.0.0.1:8090 -> backend :8000, and `/simproxy/*` -> simulator :8100. The proxy rewrites only `sim_public_url` in GET /api/mode to `<https origin>/simproxy`, so no backend restart and no change to SIM_PUBLIC_URL (which stays the hotspot address).
- Start after start-all: `.venv\Scripts\python.exe scripts\https_proxy.py` (own window). Funnel is remembered by Tailscale (`tailscale funnel status`); to turn it on again: `tailscale funnel --bg http://127.0.0.1:8090`; off: `tailscale funnel --https=443 off`.
- The laptop must stay awake and signed in to Tailscale; the phone needs no Tailscale app.
