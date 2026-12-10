# Phase E report: simulator fixes (branch sim-fixes-v1)

Spec: `docs/webapp/9_SIM_FIXES_PROMPT.md`. Branched from `origin/sim-drive-v1` (stacked on PR #18).

## E0. Reproduction on the real stack (before any change)

Stack: backend :8000 (canned, mock weather, OSRM, memory store, monitor loop every 60 s) and simulator :8100 on
`sim-drive-v1` code; Playwright 390x844; Simulation; world reset, clock 08:30; car parked at 10.087, 77.06 (panel
"Set start here"); plan from Now; Start 3 min before the departure; 60x to the first stop, then 10x.

| # | Observation |
|---|---|
| R1 | At the first stop the vehicle is `dwelling` (route: drive, **dwell 90 min**, drive; `leave_at` 15:26). The app banner says **"510 m Go straight"** (the next leg's first turn) and the bottom bar "5.0 km · 20 min to Circular Tea Plantations"; the dwell banner (`nav-dwell`) is not shown. Buttons: Reroute, voice, End: **no Next**. The dwell lasts 89 simulated min = **536 real s at 10x**, 89 s at 60x, 89 min at 1x. |
| R2a | `/sim/weather/hourly` gives **the same condition 120 km away** as in Munnar (heavy_rain at 14:00 and 15:00 in both). |
| R2b-c | The monitor (60 s) checked **4** itineraries (the navigated one plus three older trips planned today on the same server) and created 4 proposals. |
| R2d | For the navigated trip: **0 pending**; 2 `monitor_rain` proposals ("Rain forecast Thu 14:00-17:00 (95%, up to 10.0 mm/h)") were already **expired**. |
| R2e | App: no reroute card, no alert (there is no alert UI). Vehicle speed in rain: unchanged (the rain window does not touch the car). |
| R3 | Two "Rain now" presses: **2 identical windows** "heavy_rain 13:57-16:57". |

### Root causes

1. **Dwell shows the next leg** (`app/src/nav/useNavigation.ts:229` `applyLeg(null)` on arrival, then `:188-189` the
   next fix takes `driveLegs[next]` while the vehicle is still dwelling): the banner and bottom bar switch to the next
   leg at once, the overlay's dwell branch (`NavigationOverlay.tsx:38`, `dwelling = arrival && !leg`) never shows, and
   there is no action to leave: the vehicle waits for the full planned visit (`simulator/vehicle.py`, dwell segment).
2. **Weather is global** (`simulator/server.py:201-204`: "One world for the whole region: lat/lon are accepted for
   shape parity"), and the monitor reads it at one point, the trip's start (`backend/app/monitor/service.py:166-172`).
3. **Proposals expire at the plan's arrival time** (`backend/app/monitor/service.py:614` `first = min(arrivals...)`,
   `:643` `expires_at`, refreshed at `:284`): when the affected stop's *planned* time has passed (the car runs off the
   timetable, or the stop is the one being visited), the proposal expires on the next refresh, before the app polls.
4. **No advisory path**: when the decision score says "not worth it" or there is no valid replan
   (`backend/app/monitor/graph.py:125`, `:140`), nothing reaches the person; there is no alert concept.
5. **App filter** (`app/src/nav/useRerouteOffers.ts:50`): only proposals that change the driven day pass; it is not
   the break here (the proposals were for day 1) but it would hide route-only changes.
6. **The monitor watches every trip dated today** (`backend/app/monitor/loop.py:60-74`), so old test trips crowd it;
   nothing marks the trip being navigated.
7. **Weather windows stack** (`simulator/world.py:94-104` `add_weather` appends) and do not slow the car.

## What was built

| Commit | What |
|---|---|
| d49cc30 | E0: spec and the reproduction above |
| ac8602e | E1: arrival card (place, planned visit, leave time in simulated time with countdown, **Next** with distance and time, **Stay +15 min**, **End trip**; trip summary at the last stop); banner shows the visit, never the next leg (next leg as a faint line); "At each stop": Ask me (default, waits, "Time to leave" pulse) / Follow the plan / Quick (5 min); simulator `wait` dwell segments, `POST /sim/control/vehicle/leave` and `/vehicle/dwell`, `dwell_left_min`, `leaves_at`, `waits_for_next`, `next_name`; panel **Leave now** and place names |
| 54aeea8 | E2/E3 backend: located events (10 kinds, point / vehicle / poi / route ahead, defaults per kind, merge instead of stacking), weather per location, exact slowing in circles, closures stop the car at the edge; monitor reads each stop's own weather; proposals open at least 30 min; `POST /api/monitor/watch`; `GET /api/alerts`; `/api/reroute` around closures (OSRM alternatives, `no_alternative`); capability `alerts` |
| a236ca8 | Panel Events card (where, duration, radius, 10 kinds, list, delete, clear, circles on the map); old one-tap buttons become located events; fixed the panel's `control()` re-rendering from vehicle replies (it threw on Phase D's "Set start here" too) |
| 06b9923 | App: alert bar (up to 3, severity colours, +N more, details with honest actions: Continue / Replan from here / Find another route / Wait / Dismiss), circles on the app map, Start registers the watch, wider reroute filter with a debug log, mock scripted rain alert, 18 capability flags |
| 9f85b11, 2987a87 | Watch heartbeat (every minute, lapses after 3 min), per-stop weather only for planned stops, toast placement, API docs, POI events resolve coordinates, honest "no road around the closure" card, time-independent simulation flow test |

## Acceptance W1-W12

Real stack: backend :8000 + simulator :8100 on this branch, OSRM, monitor every 60 s, Playwright 390x844,
Simulation, car parked at a chosen start, plan from Now, Start. Same script at 10x and 60x.

| # | Result | Evidence |
|---|---|---|
| W1 card with leave time, countdown, Next; Next drives on at any speed | PASS | real stack 10x and 60x: card "Arrived at Chokramudi · Visit planned 1 h 30 min · Leaves at 15:00 (simulated) · in 1 h 34 min · Next: Circular Tea Plantations (4 km, 20 min)"; Next -> driving again in **0.3 s** at both speeds; second arrival seen; the 60x probe ran arrive -> Next -> arrive -> Next -> "Trip finished"; mock e2e to the last stop; simulator tests at 1x/10x/60x |
| W2 no turn while dwelling | PASS | "turn shown while dwelling: false" at 10x and 60x; banner "At Chokramudi · Leave at 15:01 · 1 h 14 min left"; mock e2e asserts no `nav-instruction` |
| W3 Ask me never leaves; plan / quick do | PASS (tests) | simulator test: waits 5 simulated hours past the planned time; plan mode leaves; shared test for the three dwell kinds. Real stack ran Ask me only |
| W4 spawn on the panel map; circles on panel and app maps | PASS | panel e2e (spawn at the marker, listed, circle layer, delete); `E-panel-events-1280.png`; app circles drawn from alerts (MapLibre fill layer, Leaflet circles) |
| W5 no duplicates | PASS | simulator test and API test: the same kind/place returns `replaced`; panel e2e: two presses, one row |
| W6 rain over a place only | PASS | real stack: heavy rain over Circular Tea Plantations -> `heavy_rain` there, **clear 20 km away**; alert only for that stop; backend test of per-stop forecasts |
| W7 alert within one monitor interval; reroute card with a better plan | PASS / PARTIAL | alerts: heavy rain 2 km ahead -> alert in **2.3 s** (10x and 60x); closure -> 0-1.7 s; rain over the next stop -> 4.4-4.7 s. Monitor proposal with a reroute card: shown in the simulation flow (rain over the first stop -> proposal 10 s, accepted, new version). On the driving run, rain over the next stop gave **no proposal**: the monitor judges against the plan's times, which were already past (the car runs off the timetable); the alert and its actions were shown |
| W8 no better plan: alert with honest actions | PASS | alert details show Continue / Replan from here (weather), Find another route / Wait / Replan (closure); "No better plan was found; you choose" |
| W9 accept swaps in place, no jump, no reload, no console errors | PASS (with a note) | closure 1 km ahead -> car stopped at the edge -> Find another route -> card -> Accept: **0 m jump, 0 reloads, 0 console errors** at 10x and 60x. At that spot OSRM had **no road around** the 300 m closure, so the card said so and the car waited until the closure was cleared; the alternative-route path is unit-tested only |
| W10 slows in rain/traffic, stops at closures | PASS | real stack: **35.7 km/h** inside heavy rain (50 / 1.4) at 10x and 60x; car stopped (speed 0, `blocked`) at the closure edge 0.9-4.9 s after spawning; simulator tests: jam exact (20 km/h, distance to 60 m), closure waits and releases on end or reroute |
| W11 1x, 10x, 60x without skipped alerts or stops | PASS 10x/60x, 1x by tests | real stack at 10x and 60x; 1x: simulator and unit tests only |
| W12 Live and ?mock=1 work; all suites pass | PASS | pytest **1008**; simulator **92**; shared unit **61**; app shell 13, screens **30**, mock journey 1, backend journeys 2, simulation flow 2, PWA 8, panel **4**; console 26. Flaky once each (passed on rerun): screens "reroute" (an off-route card came first), panel map test (once, before the fixes) |

Timings (real seconds after the event was created): alert 2.3 s (10x, 60x); closure stops the car 4.9 s (10x) / 0.9 s
(60x); reroute card 1.4-1.9 s after "Find another route"; stop alert 4.4-4.7 s. A 90-minute visit: 536 real s at
10x, 89 s at 60x (Ask me waits for Next either way).

## Defaults picked

- "At each stop" defaults to **Ask me**; the setting lives on the arrival card and is remembered on the device; a change re-sends the rest of the day from the next stop.
- While any trip is watched, the monitor checks **only** watched trips (heartbeat every minute, 3-minute expiry).
- Proposals stay open at least **30** simulated minutes.
- Alerts are polled every **5 s** (alerts are computed on request from the world, so they do not wait for the monitor loop).
- Weather per stop uses a **0.05°** grid (~5 km) for the monitor's fetches.
- Fog maps to condition `cloudy` with visibility 200 m (the backend has no fog condition; its fog rule reads visibility).
- A closure placed on a stop (where = poi) also closes the stop for the monitor (shows in `/sim/closures`).
- The old global weather/traffic controls and scenario files are unchanged; the panel's one-tap buttons fall back to them when there is no car.

## Cut / not done (spec cut order: E4)

- Scenario files with `at:`; voice for alerts; per-kind icons beyond the five existing ones.
- "Opens 10:00" on the arrival card when the next place is closed at the new ETA.
- Logging when one monitor interval at 60x could skip a whole stop.
- Proposals judged at the car's ETAs (the monitor still uses the plan's times; Replan from here re-aligns them).

## Not run

- The real stack at **1x** (simulator and unit tests only), and Live navigation on a phone.
- A closure with an actual road around it on the real stack (OSRM alternatives tested with a fake OSRM).
- n8n, Postgres stores.

## Screenshots

`docs/webapp/sim_fix_screens/`: `E-arrival-10x/60x` (arrival card), `E-panel-events-1280` (panel events map),
`E-alert-10x/60x` (alert bar), `E-reroute-10x/60x` (reroute card).
