# Running Orbis

One backend (`backend.app.main:app`, FastAPI) serves the API at `/api`, and, once they are built, the traveller app
at `/` and the monitoring console at `/console/`. Settings are environment variables read from `.env`
(copy `.env.example`). Variables already set in the shell win over `.env`.

## Two ways to start

| | Real use (phones, exhibition) | Offline demo (safe fallback) |
|---|---|---|
| Windows | `powershell -ExecutionPolicy Bypass -File scripts\start-real.ps1` | `powershell -ExecutionPolicy Bypass -File scripts\start-demo.ps1` |
| bash | `bash scripts/start-real.sh` | `bash scripts/start-demo.sh` |
| Itineraries | Supabase Postgres (`ITINERARY_STORE=postgres`, `DATABASE_URL`) | memory (lost on restart) |
| Weather | live Open-Meteo (`WEATHER_MODE=live`) | mock |
| Ranking | Gemini (`RECOMMENDER_MODE=live`, `GEMINI_API_KEY`), canned if Gemini fails (`RECOMMENDER_FALLBACK=canned`) | canned rules, no key |
| Needs | internet, `.env` with the "Real use" block filled in | nothing (road times come from `.route_cache`, or straight-line estimates) |

Both listen on `0.0.0.0:8000`, so a phone on the same network (or an HTTPS tunnel) can reach them.

**Real use** reads everything from `.env`: uncomment the "Real use" block at the end of `.env.example` in your `.env`
and comment out the matching lines higher up (python-dotenv keeps the first value of a repeated key). When
`ITINERARY_STORE=postgres` and `DATABASE_URL` are set, the script first runs `python scripts/apply_orbis_schema.py`
(creates the `orbis_*` tables if missing, never drops anything, never prints the URL), then starts the server.

**Offline demo** sets `ITINERARY_STORE=memory`, `WEATHER_MODE=mock`, `RECOMMENDER_MODE=canned` and
`RECOMMENDER_FALLBACK=canned` for its own process only, so it works whatever `.env` says.

## Front ends

The backend serves the traveller app at `/` and the console at `/console/` once they are built:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-all.ps1     # or: bash scripts/build-all.sh, or: cd app && npm run build:all
```

Until `app/dist` exists, `/` answers the backend's JSON greeting instead. Rebuild after every front-end change. For
front-end work without the backend: `cd app && npm run dev` and open `http://localhost:5174/?mock=1` (demo data, no
server needed). Phones need HTTPS: see [PHONE_TESTING.md](PHONE_TESTING.md).

## Which store is active?

`GET /api/health` answers, for example:

```json
{"status": "ok", "recommender_mode": "live", "weather_mode": "live",
 "itinerary_store": "postgres", "itinerary_store_warning": null}
```

`itinerary_store` is `memory`, `postgres` or `memory_fallback`.

**Watch for `memory_fallback`.** `make_repository` (`backend/app/services/pg_store.py`) does not stop the server when
Postgres is unusable (no `DATABASE_URL`, server unreachable, tables missing). It logs one warning at startup,
`... falling back to the in-memory store (itineraries are lost on restart).`, and carries on in memory.
`itinerary_store_warning` then holds the reason. So before trusting persistence, open `/api/health` and check that
`itinerary_store` is `postgres`.

## Other useful addresses

- `/api/capabilities`: which v2 features this server has (docs/API_V2.md section 2).
- `/api/providers`: which provider each pipeline stage is using right now.
- `/docs`: the interactive API reference.
- `/console/`: the operator console (day planner, proposals, pipeline view).
