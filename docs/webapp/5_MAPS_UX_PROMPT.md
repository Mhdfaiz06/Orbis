# 5 — Maps-style UX redesign (paste into Claude Code)

Branch from `integration-v2`: `git checkout -b ux-maps-v1`. Read first: `docs/webapp/2_DESIGN.md` (palette, fonts, tokens), `app/src/screens/itinerary/TripMap.tsx`, `backend/app/services/routing.py` (`day_route`), `backend/app/schemas/__init__.py` (`PlanRequest`, `StartIn`), `backend/app/runtime/`, `simulator/tracker.py`, `backend/app/services/live*` (position, /live), monitor proposal flow.

Rules: commits and PRs authored by Faiz only. NO Co-Authored-By, NO Claude-Session, NO "Generated with Claude Code" lines. Never commit .env, keys, tokens, *.db, node_modules. Do not touch branches main, lakshmi, lakshmi-new, vinayakAS. Do not print secrets.

## Goal
The app feels like Google Maps: the home screen IS a full-screen map showing the trip. No form-page flow. Everything else is a sheet over the map.

## Hard rule 0 — the clock
One source of truth: `now()` = real time in Live mode, simulator clock in Simulation mode (already behind the runtime Clock port). Nothing may ever be scheduled before `now()`.
- Backend: `plan` / `replan` / `set_start` clamp the first departure to `max(requested, now rounded UP to next 5 min)` when the trip date is today. Past dates are rejected (422, clear message). Opening hours, sunset, weather and traffic are evaluated from that time.
- Origin for a "today" trip = current position (device GPS in Live; simulator traveller position in Simulation), falling back to the chosen start place.
- Stops whose slot has already passed are dropped or re-slotted with a note; never shown as upcoming.
- "Replan from here" (button + automatic when the user is late): rebuilds the rest of the day from `now()` and current position, keeping visited stops as done.
- Frontend: the time pickers default to "Now" and disable earlier times. Show the active clock in the header (small, `Live 19:18` / `Sim 19:18`).
- Tests: plan at 19:11 gives first departure 19:15 or later; no `arrival < now` anywhere; simulator clock jump + replan keeps the invariant.

## Screen model (replace tab/form flow)
Single route `#/` = `MapHome`. Full-viewport map, safe-area aware, mobile first, desktop works too.
- Top: floating search pill ("Where to?") opens the Plan sheet; Live/Simulation pill beside it; profile/More as a small round button.
- Bottom sheet (draggable, 3 snap points: peek / half / full), replacing Itinerary, Trip, Group, More as sections of the sheet:
  - Peek: day title, stops count, total time, ETA to next stop.
  - Half: ordered stop list (dnd reorder kept), per-stop arrive/leave, status chips.
  - Full: day tabs, edit ops, Group, settings.
- Plan flow = a sheet with 1–2 compact steps (destination/interests/dates/budget), not a page. After "Create", the route draws on the map and the sheet drops to peek.
- Keep existing `shared/` API client, mock mode `?mock=1`, tokens and fonts. Old routes redirect to `#/` and open the matching sheet section.

## Start trip button
- Left side, vertically centred floating button (round, 56 px, sage with dark ink text per contrast rule). Label: "Start".
- Visible only when `now() >= first stop's planned departure − 10 min` (configurable) and the trip is not started/finished. Otherwise show a muted "Starts 19:45" chip.
- Tap → navigation mode.

## Navigation mode
- Map zooms to the user, heading-up, tilt ~50°, arrow marker rotates with heading, smooth interpolation between position updates (animate over the update interval, no jumping).
- Top banner: next maneuver icon + distance + street name. Bottom bar: ETA, remaining distance/time, next stop name, "End" button. Recenter button when the user pans.
- Route line: remaining part in orange-deep, passed part greyed. Auto-advance to the next stop on arrival (within 60 m), show a short "Arrived at X" toast and the dwell timer.
- Voice (optional toggle): `speechSynthesis` for maneuver prompts. Screen Wake Lock while navigating.
- Position source: Live = `navigator.geolocation.watchPosition` (high accuracy), posted to `/api/position`; Simulation = poll simulator `/sim/position` (1 s). Same code path via the runtime mode.
- Backend: `day_route` / a new `navigate(leg)` returns OSRM `steps=true` with maneuvers; we generate instruction text from maneuver type/modifier/name ourselves (OSRM gives no text). Store steps per leg in the plan response (`legs[i].steps[]`: type, modifier, name, distance, duration, location, geometry).
- Snap-to-route: project position onto the leg polyline for progress and arrow placement; off-route if > 40 m for > 8 s.

## Reroute
- Triggers: off-route; monitor proposal (traffic/weather/closure/crowd/late); user taps "Reroute".
- UI: popup card slides up at the bottom of the map (not a page): reason, time saved/lost, [Accept] [Keep current]. Auto-dismiss after 20 s = keep current (log as decline for threshold learning).
- Accept → fetch new route from current position (OSRM, steps=true), swap the polyline and steps in place with a short fade, keep camera and arrow. NO page reload, NO navigation away.
- Reuse the existing monitor proposal endpoints and decision score; add only a thin `POST /api/reroute {from, to_stop_id}` if none exists.

## Simulator side (must feel real)
- `simulator/tracker.py`: traveller moves along the real road geometry (polyline from the plan/legs), speed from style × traffic factor, emits heading. Add `GET /sim/position` fields: lat, lon, heading, speed, leg index, progress.
- Panel buttons to trigger: traffic jam on current leg, road closure ahead, rain → verify the reroute popup appears in the app within one monitor interval.

## Map library
Use MapLibre GL JS (bearing, pitch, smooth camera, vector tiles). Keep Leaflet only if the MapLibre swap fails the 14 Dec gate. Tiles: use an open style that allows this use (e.g. OpenFreeMap or MapTiler free tier key via env; never hard-code a key). Fall back to raster OSM tiles if the style fails to load. Wrap behind a `MapView` component with props (route, stops, position, heading, mode) so the library is swappable.

## Limits to state in the UI/README (don't hide)
- PWA cannot keep navigating with the screen locked or the browser backgrounded; Wake Lock keeps the screen on while the app is in front. True background navigation needs the native app later (React Native + Expo).
- No Google live traffic: ETAs use OSRM + our learned/simulated factors.
- Voice quality depends on the device's speech engine.

## Phases and cut order (freeze Mon 14 Dec, exhibition Fri 18 Dec)
1. (must, ~1 day) Hard rule 0 clock fix backend + frontend + tests.
2. (must, ~1.5 days) MapHome full-screen map + bottom sheet replacing the form pages; old routes redirect.
3. (must, ~1.5 days) Start button + navigation mode + OSRM steps + simulator traveller on real geometry.
4. (must, ~1 day) Reroute popup + in-place reroute + simulator triggers.
5. (nice) Voice, tilt polish, wake lock, arrival toasts, animations.
If behind on 12 Dec, cut in this order: voice → tilt/3D → MapLibre (stay on Leaflet with rotation faked by a heading arrow, north-up) → sheet drag snap points (use fixed half sheet).

## Acceptance (all verified in a browser at 390×844 and 1280×800, Simulation mode)
U1 Planning today at 19:11 never schedules anything before 19:15. U2 Past date rejected. U3 Home is a full-screen map with the trip drawn; no form page between open and map. U4 Start button hidden before start window, visible after; tap enters navigation. U5 Arrow moves smoothly along the road and the camera follows with heading. U6 Next-turn banner updates correctly through 5+ maneuvers. U7 Trigger a jam in the simulator → bottom popup appears; Accept reroutes in place, no reload, no console errors. U8 Decline is logged. U9 Late traveller → "Replan from here" rebuilds from now. U10 Live/Simulation toggle still works and state does not leak between modes. U11 Reduced-motion respected; contrast rules from 2_DESIGN.md hold. U12 `?mock=1` demo still works offline. Add unit tests for the clock clamp, step instruction generation, snap-to-route and off-route detection; run full backend + app tests before the PR.

Final report: what was built, what was cut, screenshots of U3–U7, known limits.
