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
| `push` | `/api/push/subscribe` exists **and** push is set up (VAPID keys and `pywebpush`); otherwise `GET /api/push/key` could only answer 503 | Lakshmi |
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

Also in the answer (integration-v2): `modes` (`["live", "sim"]`), `sim_url` (the backend's `SIM_URL`, may be internal), `sim_public_url` (`SIM_PUBLIC_URL`, default `sim_url`: the address a browser should call), `sim_reachable` (`true`/`false` in `sim`, `null` in `live`) and, after a switch to `sim` with the simulator down, `warning` in plain words. `clock` is `null` when the simulator cannot be reached.

`POST /api/mode` body: `{"mode": "sim"}` or `{"mode": "live"}`. A bad value gives `422 validation` (`ai` is not accepted yet: the backend's body forbids extra fields). The switch always happens, even when the simulator is down (then `sim_reachable: false` and `warning`). Switching does not clear the simulated world (section 4).

## 4. Simulation (a separate service; changed in integration-v2, decision C1)

The simulator is its own program, not part of the backend: `uvicorn simulator.server:app --port 8100` (owner: Lakshmi). **The backend has no `/api/sim/*` routes.** The backend reads the simulated world through its runtime adapters when the mode is `sim`; the browser (the app's simulator drawer and the simulator's own panel at `/`) calls the simulator directly at `sim_public_url` from `GET /api/mode`. The capability `sim` is on when `/api/mode` exists and the simulator answers `GET /health`.

Read endpoints (open; the backend calls them):

| Method and path | Answer |
|---|---|
| `GET /health` | `{"ok": true, "service": "orbis-simulator"}` |
| `GET /sim/state` | the whole world (below) |
| `GET /sim/clock` | `{"now": "2026-12-19T09:00:00", "speed": 60.0, "paused": false}` |
| `GET /sim/scenarios` | `[{"name": "rain_at_noon", "description": "..."}, ...]` (also `landslide_closure`, `lingerer_delay`, `traffic_jam`) |
| `GET /sim/weather/hourly?lat=&lon=&date=`, `/sim/traffic/windows`, `/sim/closures`, `/sim/crowd`, `/sim/position?itinerary_id=` | what the backend's sim adapters read |

Control endpoints (`POST`, each answers the new `/sim/state`; when the simulator has `SIM_CONTROL_TOKEN` set, each needs the header `X-Sim-Token`, else `401 unauthorized`):

| Path | Body |
|---|---|
| `/sim/control/clock` | `{"now": "2026-12-19T11:30", "speed": 60, "paused": false, "jump_minutes": 30}` (every field optional; speed 0 to 3600) |
| `/sim/control/weather` | `{"date": "2026-12-19", "from": "11:00", "to": "14:00", "condition": "rain"}`; condition one of `clear, cloudy, rain, heavy_rain, storm, hot, unknown` |
| `/sim/control/traffic` | `{"from": "2026-12-19T08:00", "to": "2026-12-19T20:00", "factor": 1.8}` (factor 1 to 3; 1.8 = drives 80% slower) |
| `/sim/control/closure` | `{"poi_id": "munnar_070", "from": "2026-12-19T00:00", "to": "2026-12-19T23:59", "reason": "Landslide"}` |
| `/sim/control/crowd` | `{"poi_id": "munnar_012", "from": "...", "to": "...", "level": "high"}` (`low`, `medium`, `high`) |
| `/sim/control/traveller` | `{"itinerary_id": "abc", "style": "punctual", "stops": [{"poi_id", "name", "lat", "lon", "arrival", "departure"}]}`; without `stops` a known traveller keeps its stops |
| `/sim/control/scenario/{name}` | `{"itinerary_id": "abc"}`; the script runs on the simulator clock's current date, so set the clock to a trip day first |
| `/sim/control/reset` | `{}` |

```json
{
  "clock": {"now": "2026-12-19T09:00:00", "speed": 60.0, "paused": false},
  "weather": [{"date": "2026-12-19", "from": "11:00", "to": "14:00", "condition": "rain"}],
  "traffic": [{"from": "2026-12-19T08:00", "to": "2026-12-19T20:00", "factor": 1.8}],
  "closures": [{"id": "closure-1", "poi_id": "munnar_070", "from": "...", "to": "...", "reason": "Landslide", "region": "munnar"}],
  "crowd": [],
  "travellers": [{"itinerary_id": "abc", "style": "punctual", "position": {"status": "at_stop", "poi_id": "munnar_032", "minutes_behind": 0, "lat": 10.08, "lon": 77.06, "...": "..."}}],
  "log": [{"kind": "weather", "message": "rain on 2026-12-19 11:00-14:00", "virtual_at": "...", "real_at": "...", "data": {}}]
}
```

Errors use the same envelope as the backend. Browser access: `SIM_CORS_ORIGINS` (comma list; default `http://localhost:5174, http://127.0.0.1:5174, http://localhost:8000, http://127.0.0.1:8000`) and the header `X-Sim-Token` is allowed. Switching the backend's mode does not clear the simulated world; use `/sim/control/reset`.

What the simulator injects reaches the monitor through the runtime (rain, closures, crowd) and the planner's traffic provider (decision C3: in `sim` mode the planner's `SimProvider` reads `/sim/traffic/windows` once per plan). The monitor loop checks active trips by itself (`MONITOR_AUTORUN`, every `MONITOR_INTERVAL_S`, and right after a clock jump in `sim`), so a suggested change appears without n8n.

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

**Live and Simulation (integration-v2).** The live service follows `POST /api/mode`: in `sim` mode
`GET .../live` uses the simulator's clock and its traveller (`GET /sim/position`; no traveller following the trip
means no position, not an error) and `POST .../position` answers `409 conflict` ("This only works in Live mode.");
in `live` mode the phone's last post is used. (`backend/app/runtime/live_ports.py`.)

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

## 7b. Curated place details (integration-v2 / place-details-v1)

`backend/app/places`, a six-stage conflation run on demand for one place (Low, Tekler and Cheah 2021: procurement,
standardisation, taxonomy, matching, unification, verification). Sources: our stored OSM/Wikidata record, Wikidata
(website, phone, coordinates), Google Places (New) Place Details (server side only, field mask limited to what is
shown). Unknown values stay `null`; every field has provenance.

`GET /api/places/{poi_id}` (rate limited per client):

```json
{"place": {"id": "munnar_012", "name": "...", "lat": 10.08, "lon": 77.06, "names_alt": [], "address": {"line": "...", "parts": {}},
           "category": "natural_landscape", "subcategory": null, "phone": "+914865231516", "website": "https://...",
           "opening_hours": {"periods": [{"day": "mon", "open": "08:00", "close": "17:00"}], "open_now": true, "special_days": [], "text": []},
           "entry_fee": null, "booking": null, "rating": 4.6, "rating_count": 31000, "price_level": null, "status": "OPERATIONAL",
           "maps_url": "https://maps.google.com/?cid=...", "tags": [], "safety": null, "accessibility": null, "monsoon_risk": null,
           "source_ids": {"google": "ChIJ...", "wikidata": "Q..."},
           "provenance": {"phone": {"source": "google", "fetched_at": "2026-12-10T09:00:00", "confidence": "source"}},
           "conflicts": [{"field": "website", "chosen": "...", "chosen_source": "google", "other": "...", "other_source": "wikidata"}],
           "match_log": [{"source": "google", "decision": "accept", "score": 0.93, "by": "rules", "distance_m": 21.4, "name_sim": 0.84}],
           "requires_verification": false, "verification_reasons": [], "completeness": 0.8, "fetched_at": "2026-12-10T09:00:00"},
 "stale": false, "enrichment": "done", "cache": "hit", "fetched_at": "2026-12-10T09:00:00", "expires_at": "2026-12-17T09:00:00"}
```

- `enrichment`: `done`, `pending` (still running after the 3 s budget; the answer is the cached or base record and the
  run finishes in the background), `base_only` (no `GOOGLE_PLACES_API_KEY`), `cap_reached` (over `PLACES_DAILY_CAP`; a
  cached record keeps being served).
- `cache`: `hit`, `miss`, `stale` (an expired record served while a refresh runs), `none`.
- `confidence` in provenance: `source`, `rule`, `llm` (zero-shot model, about 75% accurate), `verified` (reviewed).
- `entry_fee` and `booking` appear only with a source URL (official website or web search, phase 4); Google has no fee.
- Freshness: hours and status 7 days, contact/fee/booking 30 days, Google content at most 30 days.
- Unknown `poi_id`: `404 not_found`. Too many requests: `429 rate_limited`.

`POST /api/places/{poi_id}/refresh` (header `X-Monitor-Token`): re-run now. `GET /api/places/review`: records with
`requires_verification`, each with `raw` source payloads and `reviews` (audit). `POST /api/places/{poi_id}/review`
(token) `{"action": "approve" | "edit", "fields": {...}, "note": ""}`: approve marks fields `verified`; edit sets fields
with source `review`. `GET /api/places/usage`: today's Google Places count and limit.

## 7c. Clock rule, turn-by-turn navigation and reroutes (ux-maps-v1, spec 5)

**Clock rule (hard rule 0).** One clock: Kerala wall time in Live, the simulator's clock in Simulation
(`RuntimeState.now`). `POST /api/plan` answers **422** for a `start_date` before today ("...is in the past...") and
for a one-day trip today whose `daily_end_time` has passed ("...Pick tomorrow..."). For a trip that runs today the first
departure is `max(daily_start_time, now rounded up to the next 5 minutes)`; replans and `shift_dates` follow the same
rule (`shift_dates` into the past is 422). `POST /api/plan` accepts the traveller's position as `start` for a trip today.

**Replan from here.** `POST /api/itineraries/{id}/edit` with `{"op": "replan_from_here", "base_version", "day"?,
"start"?: {lat, lon}}`: today's day only (else 422). Completed and skipped stops stay as they were; the rest keep their
order and are re-timed from now and from `start` (or the last done stop); stops that no longer fit are dropped, last
first, each with a warning. The first warning is "Rebuilt the rest of day N from HH:MM.". An ordinary version (undo).

**Steps per leg.** With OSRM routing every `days[].route.legs[]` also has `geometry` (that leg's road, GeoJSON
LineString) and `steps[]`: `{type, modifier, name, exit, distance_m, duration_s, location: [lon, lat], bearing_after,
geometry, instruction}`. `type`/`modifier` are OSRM's maneuver; `instruction` is our text ("Turn left onto Munnar
Road", "At the roundabout, take the second exit", "Arrive at Mattupetty Dam, on the right";
`backend/app/navigation/instructions.py`). Straight-line routing has no steps.

**`POST /api/reroute`** (capability `navigation`) `{"itinerary_id", "from": {lat, lon}, "to_stop_id"}` ->
`{to_stop_id, name, geometry, distance_m, duration_s, steps[], source, warning}`: a road route with steps from the
traveller to one stop of the trip. Nothing in the plan changes. `404` for an unknown trip or a stop not in it. Without
OSRM: a straight line with a depart and an arrive step (`source: "haversine"` or `"straight_line"` with a warning).

**Simulator.** A traveller stop may carry `path` (the plan's `legs[i].geometry` coordinates of the leg ending there);
the traveller then drives along it. `GET /sim/position` adds `heading` (null when still), `speed_kmh`, `leg_index`,
`progress` (0..1) and `on_road`.

## 7d. Arrival, located events and alerts (sim-fixes-v1, spec 9)

**Vehicle at a stop.** A dwell segment may carry `wait: true` ("At each stop: Ask me"): the car stays until
`POST /sim/control/vehicle/leave` (drives on from where it is, no jump). `POST /sim/control/vehicle/dwell
{extra_minutes}` stays longer. Positions at a stop add `dwell_left_min`, `leaves_at`, `waits_for_next`, `next_name`
(driving positions add `next_name` and `blocked` {event_id, kind, label} when a closure stops the car).

**Located events (simulator).** `POST /sim/control/event {kind, where: {type: point|vehicle|poi|route_ahead, lat?,
lon?, poi_id?, ahead_km?}, radius_m?, start?, duration_min, severity?, label?}` -> `{event, replaced[]}`. Kinds and
defaults (radius, effect): rain 8 km x1.15, heavy_rain 8 km x1.4, thunderstorm 8 km x1.5, fog 5 km x1.3 (visibility
200 m), flood 2 km closed, landslide 1 km closed, road_closed 500 m closed, traffic_jam 1.5 km x2.5, accident 1 km x3,
crowd 1 km x1.2. The same kind over the same place and time replaces the older event. `GET /sim/events` -> `{events,
active, upcoming}`; `DELETE /sim/control/event/{id}`; `POST /sim/control/events/clear`. `GET /sim/weather/hourly`
honours events over the point (strongest wins), then the global windows; rows add `visibility_m` and `located`. A
closure placed on a place also appears in `GET /sim/closures`. The car slows inside slowing circles and stops at a
closure's edge until it ends or a reroute leaves it.

**Alerts.** `GET /api/alerts?itinerary_id=` (capability `alerts`) -> `[{id, event_id, kind: weather|closure|traffic|
crowd|hazard, event_kind, severity, title, detail, where {lat, lon, name, radius_m}, starts_in_min, ends_at, affects:
vehicle|route|stop, stop_ids, actions: [continue|replan|reroute|wait], proposal_id}]`: conditions touching the trip
within max(45 simulated minutes, 15 km of remaining road), from the car's position, its route and the remaining
stops' expected times. Live has no source of located events yet and answers `[]`. `POST /api/monitor/watch
{itinerary_id}`: navigation is running (the app re-sends it every minute); while any trip is watched, the monitor
checks only the watched trips; a watch lapses after 3 minutes. In Simulation the monitor reads each stop's own weather.
Proposals stay open at least 30 minutes. `POST /api/reroute` routes around active closures (OSRM alternatives);
`no_alternative: true` when every road found passes through one.

## 7e. Traveller profile, reasons, regions and pace (spec 16, expo cut, expo-ux-v1)

Everything here is optional and additive: a `POST /api/plan` without `profile` plans exactly as before
(`tests/backend/test_profile_golden.py` compares it with a plan made on the `expo-safe` tag).

### `POST /api/plan` with `profile`
```json
{
  "region": "munnar",
  "preferences": { "...": "unchanged" },
  "profile": {
    "members": { "adults": 2, "elders": 1, "children": 1, "infants": 0 },
    "group_type": "family",
    "districts": ["idukki"],
    "day_windows": [{ "date": "2026-12-19", "windows": [{ "start": "09:00", "end": "12:30" }, { "start": "16:00", "end": "20:00" }] }],
    "interests": [{ "key": "nature", "weight": 70 }, { "key": "devotional", "weight": 30 }],
    "pace": "relaxed",
    "crowd_policy": "quiet_times",
    "needs": { "step_free": false }
  }
}
```
| Field | Effect (backend/app/services/profile_plan.py, scheduling/profile.py) |
|---|---|
| `members` | `group_size` = the sum (entry cost for everyone, flat price); elders, children or infants: longest drive 35 min and 5 min rest after each drive |
| `group_type` | none in the planner (the app shows suggestions the traveller taps) |
| `day_windows` | 1 to 3 windows per day (each >= 60 min, gaps >= 30 min); visits and drives only inside them; the gaps are free time; 422 for overlaps or a date outside the trip |
| `interests` | weights 1..100 over the catalogue (`shared/interests.ts` = `scheduling/interests.py`); 100 = only places matching the 100-weight interests (plus must-visit); otherwise a quota pool per interest sized by its share; unknown key or `festivals` (no data) = 422 |
| `pace` | `fast` / `moderate` / `relaxed`: stay x0.75 / x1 / x1.35, at most 8 / 6 / 4 stops a day, 5 / 10 / 15 min after each drive, travel-share cap 0.45 / 0.35 / 0.35 |
| `crowd_policy` | `avoid`: places crowded at every open hour of the day are left out (unless must-visit); `quiet_times`: the scheduler's time multiplier prefers quiet hours; `ignore`: nothing |
| `needs.step_free` | `accessibility_required` and places tagged `wheelchair=no` left out |

### Response additions
- `itinerary.profile`: the profile used (null for old requests).
- `itinerary.mix`: `[{ key, label, stops, share, estimated }]`, the plan's real split (each stop counts for its highest-share matching interest, else `other`). The app's Mix sentence reads it.
- `itinerary.days[].windows`: `[{ start, end }]`, the windows of that day.
- `itinerary.days[].visits[].reasons`: `[{ kind, text, weight? }]`, at most 4, most important first, from fixed templates (`scheduling/reasons.py`). Kinds: `must_visit`, `interest`, `crowd`, `weather`, `window`, `members`, `pace`, `on_the_way`, `budget`, `recommended`. Crowd texts say "(crowd data estimated)" when the profile is the category default.

### Edit ops (`POST /api/itineraries/{id}/edit`)
- `set_stay` = `set_duration` (`minutes`).
- `set_arrival`: `{ "op": "set_arrival", "day": 1, "poi_id": "...", "arrival": "10:15" }` pins the stop's arrival (it becomes locked) and re-times the day. When the time does not work (opening hours, the day's windows, travel), the answer is `infeasible` with a violation `arrival_not_possible` whose `suggested_arrival` is the nearest time that works (5-minute steps, up to 3 h either way).

### `GET /api/regions`
`[{ key, label, kind: "district" | "area", district, place_count, categories, center: [lat, lon], bbox, with_hours_share, data_status: "ready" | "limited" | "none" }]` for the 14 districts and the preset areas (munnar, thekkady, alleppey, kochi, varkala). Counts come from `data/<key>_pois.json`; "ready" = at least 40 places in at least 3 categories. A plan for a region other than Munnar without `start` starts from the region's centre.

### `GET /api/pois` (paged)
Adds `limit` (default and maximum 1000), `offset`, `class` (category), `tag` (interest key) and `q` (name search). Still a JSON array; the `X-Total-Count` header says how many matched.

### `GET /api/plan/pace-profiles`, `GET /api/plan/capacity`
The three paces with the averages measured by `python scripts/simulate_trips.py --calibrate-pace` (`data/pace_calibration.json`), the interest catalogue, and the capacity rule: `round(avg_stops_per_day x window_minutes / 480)`, at most the pace's daily maximum. `GET /api/plan/capacity?minutes=420&pace=relaxed` answers `{ stops }`.

### Not in the expo cut (after the exhibition)
Serving places from the database and `POST /api/admin/pois/refresh`, the draft/commit API (`POST /api/itineraries/{id}/commit`: the app keeps a client-side draft instead and adds the trip to My trips on Proceed), per-age entry prices, pets, season and festival reasons, Google-added places, multi-district day blocks (one district per trip for now).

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
