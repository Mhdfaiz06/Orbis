# Phase D report: simulator drive (branch sim-drive-v1)

Spec: `docs/webapp/8_SIM_DRIVE_PROMPT.md`. Branched from `origin/ux-maps-v1` (stacked on PR #17).

## D0. Reproduction on the real stack (before any change)

Stack: backend on :8000 (canned recommender, mock weather, **OSRM routing**, memory store) and simulator on :8100,
both on `ux-maps-v1` code; app built from the same commit; Playwright Chromium at 390x844; Simulation mode; world
reset, clock 2026-12-10 08:30 paused; plan from the Plan sheet with the defaults (today, Now). Script kept out of the
repo (scratch `repro.mjs`); numbers below are its output.

| # | What we did | What happened |
|---|---|---|
| R0 | Plan at 08:30 (first stop 11:05, leave 10:55) | "Starts 10:55" chip, no Start button: correct |
| R1 | Clock to 10:47 at 1x, Start | Start showed and navigation opened, but the traveller stayed `not_started` at the plan's start: **0 m moved in 20 s**. The banner showed the first turn while nothing moved. |
| R2 | Clock to the departure at 1x | Traveller moved at **32 km/h** (the plan's 5.41 km in 10 min), not a car speed; it follows the timetable, not a driver |
| R3 | 10x | Fixes 75-105 m apart (1 s poll); 6 banners in 30 s, none skipped; usable |
| R4 | 60x | Fixes **360-530 m apart**; banner skipped **3 of 9 turns** ("Keep right at the fork", "Continue straight", one "Turn slight left"); the traveller reached the stop (`at_stop`) but **no arrival toast, no dwell timer, no advance to the next stop** |
| R5 | Distance from each stop to the end of its routed leg | **116 m, 691 m, 708 m** (OSRM snaps the destination to the nearest road; the places are off-road) |

Console errors: none in any run.

### Root causes

1. **Timetable traveller, not a vehicle** (`simulator/tracker.py`, `travellerStops()` in `useNavigation.ts`): position
   is a function of the plan's arrival/departure times. It waits at the start until the planned departure (R1), drives
   each leg in the planned minutes (R2, speed = whatever the plan says), and does not know about Start/End.
2. **No chosen start point**: the traveller always starts at the plan's start point; the simulator has no notion of
   "where the car is".
3. **Arrival by proximity to the end of the routed line** (`progressOf().arrived`, `ARRIVE_M` 60 m): stops are often
   100-700 m off the road end (R5), so a traveller parked at the place is never "arrived"; at the same time it is
   more than 40 m off the line, so it would also count as off-route. This breaks arrival at every speed when the place
   is off-road, and at 60x it is the reason no arrival showed (R4).
4. **Fixed 1 s poll and 1 s glide**: at 60x the car moves ~500 m between fixes (R4), so turns shorter than that are
   never on screen.
5. **Maneuver banner from the latest fix only**: the banner shows the next maneuver after the current snap; turns
   passed between two fixes are dropped (R4), and no "then" line helps when they come fast.
6. **Off-route timer in wall-clock time** (`OFF_ROUTE_MS` 8 s real): at 60x that is 8 simulated minutes; at 1x a stop
   off the road triggers it (cause 3).
7. **Start in Simulation depends on the timetable**: Start creates the traveller only if none exists for the trip and
   resumes the clock, so with the clock before the departure "navigation" shows a car that cannot move (R1).

## Status (work in progress, 10 Dec)

Done and tested:
- **D1** `simulator/vehicle.py`, endpoints, world integration. Simulator tests: 77 passed, covering speed x time at 1x, 10x and 60x, pause/resume, clock-speed change with no jump, vehicle-speed change rebasing, exact traffic slowing, dwell, reroute without a jump, heading, parked, a large clock jump, the API, and the old traveller still working.
- **D2**: Start and navigation on the vehicle:
  - progress-based arrival using the exact distance along the leg
  - the maneuver index only moves forward
  - off-route counted in simulated time
  - poll interval `clamp(1000/speed, 150, 1000)`, with the glide over that interval
  - "Sim 60×" chip with a 1×/10×/60× switch
  - voice off above 10×; the view widens with speed
  - vehicle dot on the map home; right-click or long-press sets the simulated location (D4)
  - `whereAmI` reads the vehicle first; a mock vehicle for `?mock=1`
  - Tests: shared unit 59; app screens 28 (including two sim-drive checks at 60×); shell 13.
- **D3**: panel Vehicle card: map, start picker, POI list, lat/lon, Park, speed field, any clock speed, and the fallback. Panel browser test: 3 passed.

Not done yet:
- The end-to-end runs on the real stack at 1x, 10x and 60x (with measured real vs simulated durations and screenshots of the panel map and the app). Root causes were measured before the change (table above); after the change, only the mock and unit tests have been run.
- Monitor-at-60x logging (D4).
- A backend test for the positions adapter. It needed no code change: the backend reads `/sim/position`, which now returns the vehicle first.
- The V1-V12 table.
- Full pytest, app backend/sim/PWA and console suites on this branch.
