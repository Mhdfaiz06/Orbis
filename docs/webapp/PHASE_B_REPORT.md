# Phase B report: maps-style UX (branch ux-maps-v1)

Spec: `docs/webapp/5_MAPS_UX_PROMPT.md`. Branched from `place-details-v1` (PR #16 was not merged yet), so the PR is
stacked on it.

## Commits

| Commit | What |
|---|---|
| 209c013 | B1 clock rule: one clock, past dates 422, today starts at now rounded up to 5 min, `replan_from_here`, clock chip, "Now" start time, Replan from here card |
| 484e8ac | B2 map home: full-screen MapLibre map behind `MapView` (raster and Leaflet fallbacks), floating top bar, draggable bottom sheet (side panel from 1024 px), old routes redirect to `#/` |
| 133e2be | B3 Start + navigation: OSRM steps per leg with our instruction text, `POST /api/reroute`, `navigation` capability, Start button, navigation overlay, simulator traveller on real road geometry |
| 948dedf | B4 reroute card: proposals for today / off-route / Reroute button, Accept swaps the route in place, 20 s keeps it and declines (logged), simulator panel one-tap triggers |
| (this) | B5 polish (voice, tilt, wake lock, arrival toast and dwell timer, glide went in with B3), navigation limits in More and README, docs, screenshots, report |

## What was built

- **Clock (hard rule 0).** `backend/app/services/clock_rule.py`, `TripRequest.not_before` used wherever a day starts.
  The planner reads `RuntimeState.now` (Kerala time in Live, simulator time in Simulation). Plan, replan and date shifts
  never schedule before now; past dates are 422. App: `Live 19:18` / `Sim 19:18` chip, the plan form follows the app
  clock and defaults to "today, Now" while 2 h of the day are left, and a trip today starts at the traveller's position
  (GPS fix in Live, simulator traveller in Simulation; ignored when more than 60 km from the destination).
- **Replan from here.** Edit op `replan_from_here` (versioned, undo works). Offered on the Trip section on a trip day and
  made the main action when the traveller is 15+ min behind or a planned stop's time has passed.
- **Map home.** `app/src/home/` and `app/src/map/` (MapLibre GL 5.24.1, OpenFreeMap "liberty", no key;
  `VITE_MAP_STYLE_URL` for another style). Plan, Itinerary, Trip, Group, More are sheet sections; the Plan sheet has
  the essentials plus "More options".
- **Navigation.** Start from 10 min before the first departure (`START_WINDOW_MIN`), heading-up, 50° tilt, the arrow
  glides between fixes, remaining route orange-deep and driven part grey, banner with maneuver icon, distance and
  instruction, ETA / remaining / next stop / End, Recenter after a pan, arrival within 60 m with toast, dwell timer and
  auto-advance, off-route after 40 m for 8 s, Wake Lock, optional voice (`speechSynthesis`). Maths in
  `shared/navigation.ts` (unit-tested).
- **Reroute.** `app/src/nav/useRerouteOffers.ts`, `RerouteCard.tsx`; reuses the proposal endpoints and decision score.
- **Simulator.** Traveller follows each leg's `path`; `/sim/position` has heading, speed, leg index, progress. Panel:
  Jam on current leg, Close the next stop, Rain now.

## Acceptance U1-U12 (Simulation mode, 390x844 and 1280x800)

| # | Result | How |
|---|---|---|
| U1 plan at 19:11 never before 19:15 | PASS | `tests/backend/test_clock_rule.py` (19:11 and 15:11 cases, clock jump + replan); app form defaults to Now |
| U2 past date rejected | PASS | 422 test; form `min` = app clock date |
| U3 home is a full-screen map with the trip | PASS | shell test (map covers the viewport at both widths), `U3-home-*.png` |
| U4 Start hidden before window, visible after, opens navigation | PASS | real stack: "Starts 09:00" then Start after the clock moved; mock test; `U4-start-*.png` |
| U5 arrow moves smoothly, camera follows with heading | PASS | real stack + OSRM, `U5-nav-*.png` (glide is visual: checked by eye on the screenshots and in the browser) |
| U6 banner through 5+ maneuvers | PASS | real stack: 5 distinct instructions on the first leg (e.g. "Continue left onto Northern Outlet Road (SH17)", "Turn left", "Turn right onto Munnar - Top Station Highway (SH18)"), `U6-turn-*.png` |
| U7 jam -> popup; Accept reroutes in place, no reload, no console errors | PASS with a note | run 1: the jam gave a card in 20 s (monitor every 10 s), Accept applied it, 0 reloads, 0 console errors. Runs 2-3 (other plans): the monitor found the jam but "no valid replan", so no card; "Close the next stop" gave the card instead. `U7-card-*.png`, `U7-after-*.png` |
| U8 decline is logged | PASS | a card left 20 s was declined with a note; `/api/monitor/status` decisions showed closure declined 1 |
| U9 late -> Replan from here rebuilds from now | PASS (tests) | backend test (done stop kept, rest from 13:05) and mock e2e; not clicked on the real stack |
| U10 Live/Simulation toggle works, no state leaks | PASS | shell tests; navigation ends when the mode changes; the clock follows the mode |
| U11 reduced motion, contrast | PASS (by construction) | reduced motion: no tilt, no camera or sheet animation, no card animation (CSS + `prefers-reduced-motion`); Start = sage with ink text, banner white on sage-deep. Not measured with a contrast tool |
| U12 `?mock=1` offline | PASS | all mock suites; the demo navigates and shows the reroute card offline |

Tests: pytest 971 passed; simulator 62; shared unit 54; app shell 13, screens 26, mock journey 1, backend journeys 2,
simulation 2, PWA 8; console 26. **Flaky:** the backend journey failed 1 of 6 runs on "Failed to load resource"
console errors (5 passes since); the runner now logs the failing URL to find it.

## Cut / not done

Nothing in the cut order was cut (voice, tilt, MapLibre and snap points all shipped). Not done:
- "Automatic" replan when late is an offer (card), not applied without a tap: the project's consent rule.
- A jam card appears only when the monitor finds a valid better plan; otherwise nothing is shown.
- Navigation in Live was not driven with a real phone GPS (code path shared with Simulation; watchPosition untested on a device).
- Off-route reroutes use OSRM without traffic, so "time saved" is free-flow time.

## Defaults picked

- PR is stacked on `place-details-v1` (PR #16 not merged).
- Sections stay as five sheet tabs (Plan via the tab or Where to?); old routes redirect to `#/`.
- New capability flag `navigation` (17 flags).
- Starting navigation in Simulation creates the simulator traveller for the trip if there is none and resumes a paused clock.
- The reroute card only shows proposals that change the day being driven; others stay in the Trip section.

## Known limits (also in More > Navigation and the README)

A web app cannot keep navigating with the screen locked or in the background (Wake Lock keeps the screen on while in
front; native app needed). No Google live traffic. Voice depends on the device's speech engine.

## Screenshots

`docs/webapp/ux_screens/`: `U1-plan`, `U3-home`, `U4-start`, `U5-nav`, `U6-turn`, `U7-card`, `U7-after`, each at
`-390` and `-1280`.
