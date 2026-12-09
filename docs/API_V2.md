# Orbis API Contract v2

## 1. Ground rules

This file is the only agreement between the app (Faiz) and the modules that Lakshmi, Vinayak and Meenakshi are building. Build to the shapes and the exact paths below; the app is being built against them today.

- **Base.** Every path starts with `/api`. JSON in, JSON out, UTF-8, `snake_case` keys. The app and the backend share one address, so there is no CORS to configure in production.
- **Times.** Local time of the region (India, no zone suffix): date `2026-12-19`, clock time `09:30`, date and time `2026-12-19T09:30:00`. Never send `Z` or `+05:30`.
- **Errors.** Always the existing envelope from `_error_body`: `{"error": {"code": "validation", "message": "Plain sentence for a person.", "details": {}}}`. Codes: `validation` (422), `not_found` (404), `conflict` (409), `unauthorized` (401), `unavailable` (503). The `message` is shown to the traveller, so write it for them.
- **Simulation-only calls in Live mode** answer `409 conflict` with the message `This only works in Simulation mode.`
- **Headers.** `Content-Type: application/json`. Server-to-server calls (reminder dispatch, monitor tick) carry `X-Monitor-Token`. Nothing else is needed from the browser.
- **Adding is fine, changing is not.** You may add fields to any response. Never rename, remove or change the type of a field listed here; the app reads them by name. Need a change? Comment on this doc first.
- **Exact paths.** The app detects your feature by checking that the path below is registered (section 2), so spell it exactly as written, including `{itinerary_id}`.

## 2. Capabilities: what the backend can do right now

`GET /api/capabilities` tells the app which features exist, so it shows only what works and never crashes on a module that has not merged yet. **Nobody has to flip a flag:** a feature is reported as on when its route is registered, so merging your endpoints turns it on.

```json
{
  "version": 2,
  "features": {
    "mode": false, "sim": false, "live": false, "reminders": false, "push": false,
    "checkup": false, "nl_parse": false, "results": false, "split": false,
    "traffic_google": false, "groups": true, "agent": true, "events": false, "learning": false
  }
}
```

| Feature | On when this path exists | Owner (proposed) |
|---|---|---|
| `mode` | `/api/mode` | Lakshmi |
| `sim` | `/api/mode` exists **and** the simulator service at `SIM_URL` answers `GET /health` (1 s timeout, cached 15 s). The backend has no `/api/sim/*` routes (section 4) | Lakshmi |
| `live` | `/api/itineraries/{itinerary_id}/position` | Vinayak |
| `reminders` | `/api/reminders/dispatch` | Lakshmi |
| `push` | `/api/push/subscribe` | Lakshmi |
| `checkup` | `/api/itineraries/{itinerary_id}/checkup` | Lakshmi |
| `nl_parse` | `/api/nl/parse` | Meenakshi |
| `results` | `/api/results` | Meenakshi |
| `split` | `/api/itineraries/{itinerary_id}/split` | Vinayak (optional) |
| `traffic_google` | `TRAFFIC_PROVIDER=google` and `GOOGLE_MAPS_API_KEY` are set | Vinayak |
| `events` | `/api/events` | Lakshmi |
| `learning` | `/api/learning/summary` | Lakshmi |
| `groups`, `agent` | already in the repo | done |

Faiz adds this endpoint (about 15 lines, a sketch, not yet run):

```python
# backend/app/capabilities.py
import os
from fastapi import APIRouter, Request

router = APIRouter()
FEATURE_PATHS = {
    "mode": "/api/mode", "sim": "/api/sim/events", "live": "/api/itineraries/{itinerary_id}/position",
    "reminders": "/api/reminders/dispatch", "push": "/api/push/subscribe",
    "checkup": "/api/itineraries/{itinerary_id}/checkup", "nl_parse": "/api/nl/parse",
    "results": "/api/results", "split": "/api/itineraries/{itinerary_id}/split",
    "groups": "/api/trips", "agent": "/api/agent/graph",
}

@router.get("/api/capabilities")
def capabilities(request: Request):
    have = {getattr(r, "path", None) for r in request.app.routes}
    features = {name: path in have for name, path in FEATURE_PATHS.items()}
    features["traffic_google"] = os.getenv("TRAFFIC_PROVIDER") == "google" and bool(os.getenv("GOOGLE_MAPS_API_KEY"))
    return {"version": 2, "features": features}
```

## 3. Mode: Live or Simulation

One switch changes where time, weather, traffic, ranking and position come from. Owner: Lakshmi (runtime code is in Faiz's v2 guide, tested).

`GET /api/mode` and `POST /api/mode` return the same object:

```json
{
  "mode": "sim",
  "clock": "2026-12-19T09:00:00",
  "weather": "mock",
  "traffic": "sim",
  "ai": "offline",
  "ai_wanted": "gemini",
  "gps": "simulator"
}
```

| Field | Values | Meaning |
|---|---|---|
| `mode` | `live`, `sim` | the switch |
| `clock` | date and time | real local time in Live, the virtual clock in Simulation |
| `weather` | `live`, `mock` | real forecast or injected rain |
| `traffic` | `osrm`, `google`, `sim` | which provider answers travel times |
| `ai` | `gemini`, `offline` | the ranking actually in use |
| `ai_wanted` | `gemini`, `offline` | what was asked for; differs from `ai` when no Gemini key exists |
| `gps` | `device`, `simulator` | who supplies the position |

`POST /api/mode` body: `{"mode": "sim"}` or `{"mode": "live", "ai": "offline"}` (`ai` is optional). A bad value gives `422 validation`. Switching mode clears everything the simulation injected (events, closures, traffic).

## 4. Simulation

All `/api/sim/*` calls need Simulation mode; in Live they answer `409`. Owner: Lakshmi.

| Method and path | Body | Answer |
|---|---|---|
| `GET /api/sim/clock` | none | `{"now": "2026-12-19T09:00:00"}` |
| `POST /api/sim/clock` | `{"now": "2026-12-19T11:30:00"}` | `{"now": "2026-12-19T11:30:00"}` |
| `POST /api/sim/events` | one event (below) | `{"ok": true, "active": 3}` |
| `GET /api/sim/scenarios` | none | `["landslide_closure", "lingerer_delay", "rain_at_noon", "traffic_jam"]` |
| `POST /api/sim/scenarios/{name}/start` | `{"itinerary_id": "abc", "speed": 10}` | a run (below) |
| `POST /api/sim/runs/{run_id}/pause` , `/resume` , `/stop` | none | a run |
| `GET /api/sim/runs/{run_id}` | none | a run |

**Events.** One object per call, `type` decides the rest. They land where the monitor already looks (`monitor.mock_rain`, closures, the simulated traffic windows), so nothing in the monitor changes.

```json
{"type": "rain",    "date": "2026-12-19", "from": "11:00", "to": "14:00"}
{"type": "closure", "poi_id": "munnar_070", "from": "2026-12-19T00:00:00", "to": "2026-12-19T23:59:00", "reason": "Landslide"}
{"type": "traffic", "factor": 1.8, "from": "2026-12-19T08:00:00", "to": "2026-12-19T20:00:00"}
{"type": "crowd",   "poi_id": "munnar_012", "level": "high", "from": "2026-12-19T10:00:00", "to": "2026-12-19T15:00:00"}
{"type": "clear"}
```

`factor` multiplies drive time (1.8 means 80% slower). `clear` removes everything injected so far. An unknown `type` gives `409 conflict`.

**A run** is a scripted scenario playing out on the virtual clock, shifted to the dates of the chosen trip:

```json
{
  "run_id": "a1b2c3d4",
  "now": "2026-12-19T11:30:00",
  "finished": false,
  "events": 2,
  "proposals": 1,
  "accepted": 0,
  "declined": 0,
  "summary": null
}
```

When `finished` is true, `summary` is an object with at least `stops_visited`, `stops_left_that_day` and `day_complete`. The app polls a running scenario every 2 seconds, so `GET /api/sim/runs/{run_id}` must be cheap.

## 5. Live tracking

The phone (Live mode) or the simulator (Simulation mode) sends a position; the backend answers where the traveller is in the plan and how late they are. Owner: Vinayak.

`POST /api/itineraries/{itinerary_id}/position`, body `{"lat": 10.0889, "lon": 77.0595, "ts": "2026-12-19T10:42:00", "speed_kmh": 32}` (`ts` and `speed_kmh` optional). `GET /api/itineraries/{itinerary_id}/live` returns the latest state with no body. Both answer:

```json
{
  "itinerary_id": "abc",
  "day": 1,
  "status": "travelling",
  "current_poi_id": null,
  "next_poi_id": "munnar_012",
  "minutes_behind": 20,
  "eta_next": "14:35",
  "pending_proposal_id": null
}
```

| Field | Rule |
|---|---|
| `status` | one of `before_start`, `travelling`, `at_stop`, `between_days`, `between_stops`, `finished`, `off_route` |
| `minutes_behind` | whole minutes; positive means late, 0 or negative means on time or early |
| `eta_next` | `HH:MM`, already adjusted for traffic from the current provider; `null` when there is no next stop |
| `pending_proposal_id` | set when this call created a delay proposal, else `null`; the proposal itself is read from `GET /api/proposals` |

**Rules.**

- The app sends at most one position every 8 seconds. Positions are not stored; only the latest state is kept in memory.
- An unknown itinerary gives `404 not_found`. A trip that has not started gives `status: before_start`, never an error.
- **Automatic delay proposal:** behind by 15 minutes or more for 10 minutes running creates one `user_delay` proposal through the existing delay check, then stays quiet for 45 minutes. It must use the same body as `POST /api/itineraries/{id}/delay` (`day`, `minutes`, `from_time`) so the existing accept and decline calls work unchanged.

## 6. Check-up, reminders, notifications and push

Owner: Lakshmi (reminder engine, dispatch, n8n flow).

**Check-up.** `GET /api/itineraries/{itinerary_id}/checkup` returns plain checks on the current plan, an empty list when all is well. It reports stops that are closed (`warn`) or close soon after the planned arrival (`info`) from the conditions report, the day check-up once the day's third stop is done (`info`), and one `info` line when conditions cannot be read. Unknown itinerary: `404`.

```json
[{"id": "closed_day2_munnar_070", "severity": "warn", "text": "Mattupetty Dam is closed on day 2.", "day": 2}]
```

`severity` is `info` or `warn`; `day` is a number or `null`.

**Dispatch.** `POST /api/reminders/dispatch` with header `X-Monitor-Token`; the body is optional (`{"itinerary_ids": ["abc"]}` limits it to those trips; without it, every trip with a day today). Each due reminder is sent once (by itinerary, version and reminder key), stored as a notification, and pushed to subscribed phones when push is set up. Answer (changed in integration-v2 to Lakshmi's implemented shape):

```json
{"now": "2026-12-19T08:50:00", "count": 1, "reminders": [{"kind": "leave_now", "key": "leave_now:1:munnar_032", "day": 1,
  "poi_id": "munnar_032", "name": "Devi Malai", "at": "2026-12-19T08:45:00", "leave_by": "2026-12-19T09:00:00",
  "arrive_at": "2026-12-19T09:27:00", "message": "Leave in 10 min (by 09:00) to reach Devi Malai at 09:27 (27 min drive).",
  "itinerary_id": "abc", "version": 1}]}
```

The monitor loop dispatches after every check by itself, so notifications appear without n8n; n8n may still call it. No token gives `401 unauthorized`; no `MONITOR_TOKEN` on the server gives `503 unavailable`. Kinds today: `leave_now` and `checkup`.

**Notifications.** `GET /api/notifications?itinerary_id=abc&since=12` returns notifications with `id` greater than `since`, oldest first, at most 50. The app polls this every 5 seconds, so it is the guaranteed channel even when push is blocked.

```json
[{
  "id": 13, "at": "2026-12-19T10:45", "kind": "leave_now",
  "title": "Time to leave for Eravikulam", "body": "About 35 minutes by road.",
  "severity": "info", "poi_id": "munnar_012", "sim": 0
}]
```

`kind` is a free word (for example `leave_now`, `rain_soon`, `closing_soon`); the app shows `title` and `body` and uses `severity` for the colour. `sim` is 1 when the notification came from a simulation.

**Push.**

| Call | Answer |
|---|---|
| `GET /api/push/key` | `{"key": "<VAPID public key>"}`, or `503 unavailable` "Push notifications are not set up on this server." when `VAPID_PUBLIC_KEY`/`VAPID_PRIVATE_KEY` are not set or the optional package `pywebpush` is missing |
| `POST /api/push/subscribe` with the browser's `PushSubscription` JSON (`endpoint`, `keys`) | `{"ok": true}`; a body without an `https` `endpoint` gives `422`; `503` when push is not set up. Subscriptions are kept in memory (lost on restart) |

The push message itself is `{"title": "...", "body": "...", "tag": "<kind>"}`. A dead phone (HTTP 404 or 410) is removed and must not stop delivery to the others.

## 7. Plain-language parse and results

Owner: Meenakshi.

**Parse.** `POST /api/nl/parse` turns a sentence into the planner's preferences. It never plans anything; the traveller reviews the result first.

```json
// request
{"text": "3 days in Munnar from 19 December, we love tea and waterfalls, budget 20000, no long drives"}

// answer
{
  "preferences": {
    "destination": "Munnar", "start_date": "2026-12-19", "number_of_days": 3, "budget": 20000,
    "interests": ["tea", "waterfalls"]
  },
  "missing": ["group_size"],
  "assumptions": ["Year taken as 2026", "Budget taken as rupees"],
  "source": "rules"
}
```

- `preferences` holds only the fields it found, using the exact names of `Preferences` in `dashboard/src/types.ts`: `destination`, `start_date`, `number_of_days`, `budget`, `currency`, `daily_start_time`, `daily_end_time`, `travel_mode`, `interests`, `preferred_categories`, `must_visit`, `group_size`, `accessibility_required`, `weather_condition`.
- `missing` lists required fields it could not find. `assumptions` lists, in plain words, anything it filled in on its own. It never invents a place or a date silently.
- `source` is `rules` (no AI) or `llm` (Gemini helped). `text` over 600 characters is cut; an empty text gives `422`.

**Results.** `GET /api/results` serves `evaluation/results.json` as it is. The shape is one object of named sections, each a flat object of metric name to number or short text, so the Insights screen can show it without knowing the metrics in advance:

```json
{
  "generated_at": "2026-12-06T10:00:00",
  "recommender": {"example_metric": 0.0, "cases": 40},
  "scheduler": {"example_metric": 0.0}
}
```

The values above are placeholders for the format only. If the evaluation has not been run, answer `404 not_found` with the message `No evaluation results yet.`

## 8. Endpoints that already exist (do not change)

The app depends on these exactly as they are on `v1-complete`. Types are in `dashboard/src/types.ts`. Do not rename, remove or reshape anything here; add fields only.

| Area | Calls |
|---|---|
| Planning | `POST /api/plan` (body `{preferences, region, include_lunch}`; can take up to a minute), `GET /api/pois?region=&q=&limit=`, `GET /api/health`, `GET /api/providers` |
| Itinerary | `GET /api/itineraries/{id}` (optional `?version=`), `GET /api/itineraries/{id}/head`, `GET /api/itineraries/{id}/versions` |
| Editing | `POST /api/itineraries/{id}/edit`, `GET /api/itineraries/{id}/suggestions`, `POST /api/itineraries/{id}/undo`, `POST /api/itineraries/{id}/restore` (a stale `base_version` gives `409` with `details.head_version`) |
| Conditions and monitor | `GET /api/itineraries/{id}/conditions`, `POST /api/itineraries/{id}/check` (answer `{"proposal": {...} or null}`), `POST /api/itineraries/{id}/delay`, `POST /api/monitor/tick` (token) |
| Proposals | `GET /api/proposals?itinerary_id=&status=pending`, `POST /api/proposals/{id}/accept` (body `{base_version}`), `POST /api/proposals/{id}/decline` (body `{note}`). A proposal changes nothing until accepted. |
| Closures | `POST`, `GET` `/api/conditions/closures`, `DELETE /api/conditions/closures/{id}` |
| Groups | `POST /api/trips`, `POST /api/trips/{code}/join`, `PUT /api/trips/{code}/members/{member_id}/preferences`, `GET /api/trips/{code}`, `POST /api/trips/{code}/plan` (Bearer token; the app uses the existing client in `dashboard/src/groups/api.ts`) |
| Agent | `POST /api/agent/environmental-update` (body `{trip_id, environmental_data: {closures: [...]}}`), `GET /api/agent/graph` |

Proposal `source` values the app already understands: `monitor_rain`, `monitor_fog`, `monitor_closure`, `user_delay`, `monitor_peak`. A new source needs a line here first, because the app shows a label for each.

## 9. Owners, acceptance checks and change rules

Your part is done when its check below passes against a running server (`uvicorn backend.app.main:app --port 8000`) and `GET /api/capabilities` shows your feature as `true`. PowerShell shown; `$h` is the base address.

| Owner | Done when | Check |
|---|---|---|
| Lakshmi: mode and sim | switching works and an injected rain event is seen by the monitor | `$h="http://localhost:8000"; irm -Method Post "$h/api/mode" -ContentType application/json -Body '{"mode":"sim"}'` shows `"weather": "mock"`; then post a rain event and `POST /api/itineraries/{id}/check` returns a proposal |
| Lakshmi: reminders and push | a due reminder is stored once and listed | `irm -Method Post "$h/api/reminders/dispatch" -Headers @{"X-Monitor-Token"="dev"}` twice: the second call returns an empty list; `GET /api/notifications?itinerary_id={id}` shows it |
| Lakshmi: check-up | returns a list, never an error | `irm "$h/api/itineraries/{id}/checkup"` |
| Vinayak: live | a position at the first stop reads `at_stop`; a long lateness makes one proposal | `irm -Method Post "$h/api/itineraries/{id}/position" -ContentType application/json -Body '{"lat":10.0889,"lon":77.0595}'` returns a state with all eight fields |
| Meenakshi: parse | the example sentence in section 7 fills at least destination, days and interests | `irm -Method Post "$h/api/nl/parse" -ContentType application/json -Body '{"text":"3 days in Munnar, tea and waterfalls"}'` |
| Meenakshi: results | the endpoint serves the file | `irm "$h/api/results"` |
| Faiz: capabilities and app | the app reads capabilities and hides missing features | `irm "$h/api/capabilities"` |

**Change rules.**

- Your tests live next to your code and pass with `pytest -q` before you open the PR; the PR text names the section of this file it implements.
- A change to a shape in this file is proposed as a comment on this doc, agreed with Faiz, and then edited here before any code changes.
- Until your endpoint exists, the app uses a mock built from the examples in this file, so an example here that is wrong becomes a bug in the app. Tell Faiz when your real answer differs from the example.
- Branch: start from `v1-complete`. Merge target: `v1-integration`.
