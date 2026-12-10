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
