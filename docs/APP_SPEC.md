# Orbis traveller app: screen spec and Flutter blueprint

This describes the traveller web app in `app/` (branch `integration-v2`) exactly enough to rebuild it in Flutter, screen by
screen. The web app is the reference: where this file and the app disagree, the app and its tests win, and this file
should be fixed.

- API shapes: [`docs/API_V2.md`](API_V2.md) (v2 endpoints) and `shared/types.ts` (all types, including v1).
- Design tokens: [`design/design-tokens.json`](../design/design-tokens.json). The web app generates `app/src/theme.css`
  from it (`node scripts/gen-tokens.mjs`); Flutter should generate its `ThemeData` from the same file.
- Screenshots: [`docs/screens/`](screens/), every state at 390 × 844 (`*-390.png`) and 1280 × 800 (`*-1280.png`),
  made by `cd app && npm run screens` with a fixed clock, so they are stable.
- Mock data (the offline demo, `?mock=1`): `shared/mock.ts`, `shared/mockData.ts`, `shared/mockRuntime.ts`,
  `shared/mockGroups.ts`, `shared/mockWeather.ts`, and the example plan `docs/examples/` it loads.
- Acceptance suite for the port: the browser tests in `app/tests/` (section 12). A Flutter build is done when it
  passes the same journeys.

## 0. Look and feel (docs/webapp/2_DESIGN.md)

- **Palette** (tokens in `design/design-tokens.json`): cream page `#F7F2EB`, beige cards `#EAE2D6` with a soft shadow,
  sage `#8B9A6E` for the brand, selected chips and tabs, the route line and progress; sage-deep `#4B5A36` for links and
  sage-family text; one orange `#FF5A22` fill per screen for the thing to do next (Plan my trip, Apply) and for the
  Simulation state; ink `#1F2A1C` text. Text on sage or orange fills is ink (never white). Orange or sage are never
  used as text on cream; warnings as text use orange-deep `#B8420F`. Every text pair passes 4.5:1 (checked in
  integration-v2; the OK badge uses sage-deep text because green on sage-soft is 4.1:1).
- **Type**: Fraunces 600 for headings (28 / 22 / 18 px), Inter 400/500/600 for text (16 px, line height 1.5), both
  self-hosted, Latin subset, `font-display: swap`. Times, minutes and rupees use tabular figures. A monospace face only
  for codes (the trip join code).
- **Shape**: cards 16 px radius, controls 12 px, chips fully round, sheets 24 px top corners; spacing 4, 8, 12, 16, 24,
  32, 48; tap targets at least 44 px; focus ring 3 px orange-deep, offset 2 px.
- **Brand**: the mark is a sage ring with an orange dot on it (`app/src/ui/Brand.tsx`, `LogoMark`); wordmark "Orbis"
  in Fraunces; tagline "Trips that adapt to the day." App icons: the same on cream (`scripts/gen-pwa-assets.mjs`).
- **Components** (`app/src/ui/`): buttons (primary orange, default sage-soft with sage-deep text, `button-sage`,
  `button-text`), chips (selected = sage fill, ink text, a drawn check), sheets (slide up, trap focus, Escape closes),
  toast and snackbar, banners (sage-soft info, orange-soft warning), skeletons (beige shimmer), empty states (an
  illustration, one sentence, one action; `Illustration` in `Brand.tsx`), stat tiles, a CSS bar chart.
- **Motion** (CSS only, transform and opacity): page change fades and rises 8 px (240 ms); buttons press to 0.97;
  chips pop 1.04 with a spring; sheets slide up (420 ms); a new proposal card drops in with a spring once; stop cards
  fade up 40 ms apart (first 8); the current planning step pulses; the Simulation line under the top bar wipes in.
  `prefers-reduced-motion: reduce` cuts every animation and transition to 1 ms.
- **Loading** is a skeleton, never a blank spinner (small inline spinners stay on buttons); the planning screen shows
  three steps lighting up in turn ("Choosing places", "Planning the days", "Checking weather and hours") over a
  route line that draws itself.
- **Performance**: the Plan screen ships alone; Itinerary (with Leaflet and dnd-kit), Trip, Group and More load when
  first opened (`React.lazy`), and the service worker precaches every chunk. First download about 103 KB gzip JS.
  Lighthouse mobile on the built app (integration-v2, 9 Dec): Performance 83 (welcome) / 88 (Plan), Accessibility 100,
  Best practices 100.

## Intro (first visit)

Rules in `app/src/shell/intro.ts` (pure functions):

- **Splash** (`Splash.tsx`): cream screen, the ring draws itself (700 ms), the orange dot runs once around it (600 ms),
  "Orbis" and the tagline fade in, then the screen lifts away; at most **1.6 s**; any tap or key skips it. Once per
  browser session (`sessionStorage orbis.splash.seen`), never when the installed app opens after the first run, never
  over a deep link (`?trip=`, or a hash other than `#/plan`). Reduced motion: the still logo for 600 ms, then a fade.
- **Welcome** (`#/welcome`, `screens/welcome/Welcome.tsx`; `welcome-*.png`): only on the first visit ever
  (`localStorage orbis.onboarded` not set), not in demo mode, not from an invite. Headline "Plan once. Orbis adapts
  when the day changes.", the sub line, **Plan a trip** (orange; remembers `orbis.onboarded` and goes to `#/plan`),
  **See how it works** (`#/how`), **Try the demo** (`/?mock=1#/plan`), a hill drawing and "Munnar, Kerala".
- **How it works** (`#/how`, `Onboarding.tsx`; `onboarding-*.png`): three cards ("Tell us what you like", "Get a
  day-by-day plan", "Stay on track"), dots, **Next** (sage), swipe, **Skip** (top right) and **Start planning**
  (orange) on the last; finishing or skipping sets `orbis.onboarded`. Also from More, "How Orbis works".
- Storage blocked (private mode): the splash shows at most once per page load and the welcome page is skipped.

## 1. Navigation map

**Map home (spec 5, ux-maps-v1).** The home screen is the trip's day on a full-screen map (`app/src/home/MapHome.tsx`,
map behind `app/src/map/MapView.tsx`: MapLibre GL with OpenFreeMap vector tiles, raster OpenStreetMap when the style
does not load, Leaflet without WebGL or with `?map=leaflet`). A floating top bar: **Where to?** (opens Plan), the clock
chip (`Live 19:18` / `Sim 19:18`), Live | Simulation, and a round More button. The five sections below are parts of a
bottom sheet with three heights (peek: day title, stops, times, next stop; half; full), dragged by its handle or
summary; from 1024 px the sheet is a side panel. After planning the route draws and the sheet drops to peek. Old routes
(`#/plan`, `#/trip`, ...) open their section and the address becomes `#/`. A map pin opens its stop. **Start** (round,
56 px, sage, left middle) shows from 10 minutes before the day's first planned departure (before that a muted "Starts
09:00"); it opens navigation (next-turn banner, ETA and remaining distance, End, Recenter, arrival within 60 m with the
dwell time, voice toggle, screen kept on) and the reroute card (a proposal for today, off-route, or Reroute; 20 s
without an answer keeps the route and declines the proposal). Navigation limits are listed in More.

The five sections (formerly tabs):

| Tab | Route | Shown when | Screen |
|---|---|---|---|
| Plan | `#/plan` (default) | always | the plan form and the plain-language box |
| Itinerary | `#/itinerary` | always | the current trip, day by day, with map and edits |
| Trip | `#/trip` | always | the trip as it happens: next stop, suggested changes, simulator |
| Group | `#/group` | capability `groups` | start or join a group trip |
| More | `#/more` | always | My trips, install, permissions, mode, insights, server facts |

Rules (`app/src/shell/routes.ts`):

- The tab comes from the URL hash, so the back button moves between tabs. An unknown route, or the route of a hidden
  tab, shows Plan. The hash is left alone, so a tab that appears once capabilities load is then shown.
- Changing tabs scrolls to the top.
- `?trip=CODE` in the address opens the Group tab (once the server says it has `groups`) with the code filled in.
- `?mock=1` switches the whole app to offline demo data (section 10).
- Planning, a group plan and "Open" in My trips go to Itinerary when they finish.

The top bar shows "Orbis", a small **Demo** badge in demo mode, and the **mode toggle** when the server has `mode`
(`app/src/shell/ModeToggle.tsx`, state in `app/src/state/ModeContext.tsx`): a two-segment pill **Live | Simulation**
(signal-bars and flask icons; Live selected = sage fill, Simulation selected = orange fill, ink text; `aria-pressed`).
It is hidden until `GET /api/mode` answers, so it never shows a wrong mode first. Tapping the other segment switches at
once: `POST /api/mode {mode}`, a spinner in that segment for at least **400 ms**, then a toast for 4 s ("Simulation
mode. Time and weather now come from the simulator." / "Live mode. Real time, live weather and your phone's
position."). In Simulation a 3 px orange line sits under the top bar on every tab. When the answer has
`sim_reachable: false`, an orange-soft banner under the top bar says "The simulator is not reachable at <address>.
Checks are paused until it is." with **Check again** (`GET /api/mode`) and **Switch back to Live**. The mode is
re-read every 15 s. Under the top bar, when the device is offline, a dark bar says
"You are offline. Showing what is saved on this device." (`offline-390.png`).

## 2. Capabilities (feature gates)

At start the app calls `GET /api/capabilities` once (`shared/capabilities.ts`):

- demo mode: every feature on;
- an answer with `features`: the 17 known flags (`navigation`: `POST /api/reroute`, added in ux-maps-v1), each exactly `true` or treated as `false` (unknown flags ignored);
- 404 (old backend), an error, or an answer of the wrong shape: **every flag false**, the "fallback". The More screen
  says which one happened: "Reported by the server.", "The server did not say, so only the basic features are
  shown.", or "Demo data (?mock=1): every feature is on."

| Flag | What it shows |
|---|---|
| `groups` | Group tab |
| `nl_parse` | the plain-language box on Plan |
| `mode` | mode toggle in the top bar and the Mode card on More; the "Simulated time" strip on Trip in `sim` mode |
| `sim` | the simulator drawer on Trip (only in `sim` mode). On when the simulator service answers (the backend has no `/api/sim/*`; see API_V2 section 4) |
| `live` | live next stop and lateness from `GET .../live`; "Share my location" (not when `gps` is `simulator`) |
| `checkup` | Check-up card on Trip |
| `reminders` | Notifications card on Trip |
| `push` | Notifications row in Permissions |
| `results` | Insights card on More |
| `learning` | the Learning card on More (`GET /api/learning/summary`: trips, events, share from simulation, last run) |
| `discover` | the "Recommended for you" card under the day's stops and its sheet (proposed `GET /api/discover`; not on any branch yet, so off on a real server) |
| `places` | the place details block in the stop sheet |
| `split`, `traffic_google`, `agent`, `events` | not used by the app yet |

A hidden feature never throws and never shows an empty card. Test: `app/tests/shell.mjs` "capabilities all false".

**A feature that is only partly there** (its flag is on, but an address or field it needs is missing; seen on a
teammate branch, 2026-12-08) must not break the screen:
- `GET /api/mode` without a usable `clock` (`YYYY-MM-DDTHH:MM…`): the Trip screen uses the device clock. Missing
  section 3 fields are logged once as a warning.
- `GET /api/notifications` or `GET .../checkup` answering 404, or not answering a list: that card is hidden and not asked
  again until the page reloads (one warning, no repeated polling).
Test: `app/tests/flow-backend.mjs` "partial v2 server".

## 3. Errors

Every v2 failure becomes one `ApiError` (`shared/runtimeApi.ts`) whose `message` is shown as it is:

- the server's envelope `{"error": {"code", "message", "details"}}` gives `code` and `message`;
- a FastAPI `{"detail": "..."}` string becomes the message;
- otherwise a sentence by status: 400/422 "Some of the details are not right. Check them and try again.", 401 "You
  are not allowed to do that.", 404 "That was not found on the server.", 409 "This changed elsewhere. Reload and try
  again.", 503 "This is not available on this server right now.", others "Something went wrong on the server. Try
  again in a minute.";
- no answer at all: code `network`, "Could not reach the Orbis server. Check your connection and try again."

The v1 calls (plan, edits) use `PlannerError` from `shared/api.ts` the same way. A 409 on an edit is not a message:
it opens the conflict dialog (section 5.6). Errors are shown next to what failed (an error line under a card, or the
error snackbar), never as a blocking alert. Screenshot: `error-390.png` (the plan answered 503).

## 4. Plan screen (`#/plan`)

Purpose: describe the trip and plan it. Screenshots: `plan-form-*.png`, `plan-nl-filled-*.png`, `planning-*.png`,
`error-*.png`. Code: `app/src/screens/plan/PlanScreen.tsx`, rules in `planForm.ts`.

**Plain-language box** (only with `nl_parse`). Label "Describe your trip in your own words", a text area and "Fill
the form" (disabled while empty). Calls `POST /api/nl/parse` `{text}`; answer `{preferences, missing, assumptions,
source}`.

- Only the fields the sentence gave change; nothing is planned. The traveller reviews and presses Plan.
- A badge says where the reading came from: "Rules" or "AI".
- `missing` fields are listed in words ("how many people", …) and those form fields are highlighted until edited.
- `assumptions` are listed as they are ("Budget taken as rupees").
- A destination without data adds a note: "Orbis has places for Munnar only so far; <X> is not available yet."
- More than 7 days becomes 7 with the note "Trips can be up to 7 days here, so N became 7."
- Failure: the API message, or "The sentence could not be read. Fill the form instead."

**Form** (defaults with today = the device's date):

| Field | Default | Rule (message) |
|---|---|---|
| Destination | Munnar (the only region with data) | "Choose a destination." |
| Start date | tomorrow | "Choose a start date."; before today: "The trip cannot start in the past." |
| Days | 2 | 1 to 7: "Choose 1 to 7 days." |
| Budget (₹) | 15000 | above 0: "Enter a budget above zero." |
| People | 2 | 1 to 30: "Enter 1 to 30 people." |
| Day starts / Day ends | 09:00 / 18:00 | both: "Enter both times."; end after start: "The day has to end after it starts." |
| What do you enjoy? | Nature, Tea | chips: Nature, Tea, Viewpoints, Waterfalls, Heritage, Wildlife, Adventure, Religious, Museums; at least one: "Choose at least one interest." |
| Must-see places | none | search after 2 letters, 250 ms pause, `GET /api/pois?region=…&q=…&limit=12`, up to 6 results, chips to remove |
| Getting around | Car | Car, Bus and train, Bicycle, Walking (`driving`, `transit`, `cycling`, `walking`) |
| Weather | Usual weather | or Expect rain (`clear`, `rain`) |
| Step-free places only | off | `accessibility_required` |
| Keep a lunch break | on | `include_lunch` |

Interest chips with a category also fill `preferred_categories` (nature→nature, viewpoint→viewpoint,
heritage→historical, wildlife, adventure, religious, museum); Tea and Waterfalls only match place text. The request
body is `PlanRequest` (`planForm.ts toRequest`): `{region, include_lunch, preferences: {destination, start_date,
number_of_days, budget, currency, daily_start_time, daily_end_time, travel_mode, interests, preferred_categories,
must_visit, group_size, accessibility_required, weather_condition}}`.

**Planning** (`POST /api/plan`). Invalid fields are not sent. While waiting, a full-screen progress view: spinner,
"Planning your trip", a hint that changes with time (0 s "Finding places", 4 s "Checking weather", 9 s "Ranking places
for you", 16 s "Building your route", 24 s "Optimising the day order", 35 s "Still working. Planning can take up to a
minute."), the seconds, and **Cancel** (focused).

- Never time the request out on the client: the planner can take a minute.
- Cancel aborts the request and says "Planning was cancelled. Your choices are kept." All entries stay.
- Failure: the error under the form; the form keeps its values.
- Success: the plan becomes the current trip, is added to My trips, and the Itinerary tab opens.

## 5. Itinerary screen (`#/itinerary`)

Purpose: see and change the plan. Screenshots: `itinerary-*.png`, `stop-menu-*.png`, `remove-with-replacements-*.png`,
`history-*.png`, `read-only-past-trip-*.png`, `empty-itinerary-*.png`. Code: `app/src/screens/itinerary/`, editing
rules in `shared/editor/useEditor.ts`.

**Data.** `GET /api/itineraries/{id}` (the head). Header: the trip title ("Munnar · 19–21 Dec 2026"), then
"N stops · N days · X h Y min driving · ₹N entry", and **History**. Plan warnings show as a yellow list.

**States.**

- No trip: "No trip yet." / "Plan one to get started." with "Plan a trip".
- Opening: "Opening your trip…".
- The trip is gone from the server: the error and "Remove from My trips".
- Past trip (last day before today): banner "This trip is over. You can look at it, but not change it." No edit
  controls.

**Days and map.**

- Day chips "Day 1 · Sat, 19 Dec". The first day shown is today's day during the trip, else day 1.
- The map (OpenStreetMap tiles) shows the day's start "S", numbered stops and the road line. **Bigger map** / **Smaller
  map** / **Hide map** / **Show map**.
- Day line: "Day 1: 4 stops · 1 h 28 min driving · ₹0 entry · ends 15:00".

**Stop card.**

- Number, name, "09:21–09:51 · Viewpoint · 30 min", and the entry fee ("Free entry", "₹50", "Entry fee not known").
- The travel leg above it: "21 min · 12.0 km to get here".
- Condition flags: Open, Indoor, Usually busy, Rain risk, Closes soon, …; estimated values carry an "estimate" tag.
- **Change** opens the stop sheet.
- A drag handle, and **Move up** / **Move down** for people who cannot drag. A move goes to `move_stop` within the day:
  "Moved X to stop N."
- Locked stops cannot be moved or removed.

**Stop sheet** (title = the place):

- "Replace with another place": removes the stop and opens the suggestions sheet titled "Instead of X, try".
- "Remove this stop": the same, with **Leave it removed**.
- "Move to another day": day chips; moves the stop to the end of that day ("Moved X to day N.").
- "Change how long (30 min)": 15, 30, 45, 60, 75, 90, 120, 150, 180, 240 min plus the current value; Save ("X: stay
  changed.").

**Suggestions sheet.**

- Places that fit the gap, from the remove answer (`suggest: 5`) or `GET .../suggestions`. Each shows its reason and
  score parts, with **Add**.
- Adding says "Added X to day N.". "No other place fits this gap." when there are none. While loading: "Finding places
  that fit…".

**Edits.**

- Every change is `POST /api/itineraries/{id}/edit` with `{op, …, base_version}`. The ops are `remove_stop`,
  `move_stop`, `set_duration` and `add_stop`.
- Success shows the snackbar with **Undo** for 8 s (12 s for errors). Undo is `POST .../undo {base_version}`.
- An answer that does not fit shows its reason as an error snackbar and changes nothing.
- Remove and add are separate versions: Undo after "remove and add a replacement" takes the replacement out; the
  removal stays until undone again or restored.

**History sheet.**

- `GET .../versions`: one row per version: "Planned", "Your change", "Suggested change applied", "Restored".
- Tapping a row previews that version (`GET /api/itineraries/{id}?version=N`) as a diff; "Same stops and times as
  now." when nothing differs.
- **Restore** is `POST .../restore {version, base_version}` and says "Restored version N.".

**Change made elsewhere.**

- Every 10 s the app checks `GET .../head`; a newer version, or a 409 on an edit, opens the dialog "This trip changed
  elsewhere".
- Its only way out is **Reload**, which loads the head. Closing the dialog reloads too.

**Recommended for you** (with `discover`; `discover-*.png`, `Discover.tsx`). Under the day's stops, a sage-soft card
"Recommended for you · N places that fit this trip" with **See them**, which opens a sheet: a search box (filters by
name and category: the place search) and horizontally swiping cards (scroll snap): category badge, name in Fraunces,
one-line reasons from the data (never invented numbers), up to two badges in plain words, an orange outline and a
"Hidden gem" badge on every fifth, and **Add to day N** (`POST .../edit {op: "insert_stop", position: "best"}`: the
import). Places already in the trip are left out; an add that does not fit shows the server's reason under the card.
Hidden on past trips.

**Place details** (with `places`; `PlaceDetails.tsx`, `GET /api/places/{poi_id}`). At the top of a stop's sheet:
today's hours for the stop's date ("Open 08:00–17:00", "Closed on Saturday" in red, or "Opening hours not known"),
phone (tap to call, `tel:`), website (host shown, opens a new tab), rating ("4.6 of 5 from 31,000 reviews"), entry fee
only with a source link (else "Entry fee not known"), a Book button only when a booking URL with a source exists, a
red "Reported closed" badge for closed statuses, monsoon/safety notes, "Last checked YYYY-MM-DD", "still checking more
sources" while enrichment is pending, and an "Unverified" tag with plain reasons when `requires_verification`. Every
value has a small source tag (Google, OpenStreetMap, Wikidata, Official site, Example, AI-tagged, Checked); "Some
details from Google Maps." when any field came from Google. A skeleton while loading; a plain line on error.

**Wide screens** (1100 px and up): the day list on the left and the map on the right, the map sticky under the top
bar.

## 6. Trip screen (`#/trip`)

Purpose: the trip as it happens. Screenshots: `trip-*.png`, `proposal-*.png`, `simulator-*.png`,
`running-late-*.png`, `empty-trip-*.png`. Code: `app/src/screens/trip/`, rules in `tripLogic.ts`.

**Empty:** "No trip yet." / "Plan one to get started. Your next stop and live updates show here." with "Plan a
trip".

**Next stop card.**

- With `live`: `GET /api/itineraries/{id}/live` every **15 s** gives the status. Status texts: "Trip not started yet",
  "On the way", "At a stop", "Done for today", "Between stops", "Trip finished", "Off the planned route".
- The badge: "N min behind", "On time" or "N min early".
- The card shows "Day 1 · planned 09:21 · arriving about 09:35" (`eta_next`) and "You are at X" when at a stop. Error:
  "Live position is not available."
- Without `live`: the next stop by the clock (the simulator clock in `sim` mode, else the device clock):
  - before the trip: the first stop, with "The trip starts on day 1.";
  - after the trip: "This trip is over.";
  - on a day between trip days: "Next stop is on day N.";
  - after the day's last stop: "Done for today. Day N starts with:";
  - after the trip's last stop: "All stops are done. Have a safe trip home.".
- **Navigate in Google Maps**:
  `https://www.google.com/maps/dir/?api=1&destination={lat},{lon}&travelmode=driving`, opened outside the app (the Maps
  app on phones).

**Share my location** (with `live`, and `gps` is not `simulator`).

- A switch: "Only while this screen is open. Used to tell how late you are."
- Asks for location only when switched on. Foreground only, and stops when the screen closes.
- At most **one position per 8 s**: `POST .../position {lat, lon, speed_kmh?}`. The answer is the new live state.
- Shows "Finding your position…" then "Position sent N times.", plus "The screen stays on while sharing." when wake
  lock exists (the screen is kept on while sharing).
- A blocked permission turns the switch off with "Location is blocked for this site. Allow it in the browser settings
  to share your position.".

**Suggested changes.**

- `GET /api/proposals?itinerary_id=…&status=pending` every **10 s**.
- Card title by source: "Rain expected", "Fog expected", "A place is closed", "Running late", "Very busy", anything
  else "Suggested change". It shows the reason and the diff.
- **Apply** is `POST /api/proposals/{id}/accept {base_version}`, then the snackbar "Applied: <reason>." with Undo.
- **Decline** opens "Decline this change?" with "Why? (optional)" (placeholder "We will take umbrellas"), then
  `POST .../decline {note}` and "Declined. The plan stays as it is.".
- **Check now** is `POST .../check`: either a new card or "Checked: nothing in the plan needs to change.".
- Empty: "Nothing to change right now."

**I'm running late.** A sheet "How late are you?" with 15, 30, 45, 60, 90 and 120 min; "Day N, from HH:MM. Orbis
checks whether the rest of the day still fits." It calls `POST /api/itineraries/{id}/delay`, then shows either "A
change is suggested below." (a `user_delay` proposal) or "Everything still fits. No change needed."

**Check-up** (with `checkup`).

- `GET .../checkup`: a list with `warn` / `info` colours.
- "All good." when the list is empty; "Checking the plan…" while loading; "The check-up is not available." on error.

**Notifications** (with `reminders`).

- `GET /api/notifications?itinerary_id=…&since=<last id>` every **5 s**. The list shows the newest first (at most 20),
  each with title, body and time ("10:45", plus " · simulation" when `sim` is 1). New arrivals also pop up briefly.
- `severity` sets the colour.
- Empty: "Nothing yet. Reminders appear here."
- This list is the guaranteed channel even when push is blocked.

**Weather and opening hours.** `GET .../conditions`: one line per day ("Day 1 · Sat, 19 Dec: Mostly dry. 14–22 °C")
with an "example data" tag for estimates.

**Simulated time** (in `sim` mode). An orange-soft strip at the top of Trip: "Simulated time: Sat 19 Dec, 11:30 · 60x ·
Position: Simulated traveller" (or "· paused"). The time comes from the simulator's clock (`GET /sim/state` every
**3 s**, run forward at its speed each second in between), else `clock` from `GET /api/mode`, else the device.

**Simulator drawer** (`SimulatorDrawer.tsx`; with `mode` and `sim`, only in `sim` mode). It calls the simulator
service itself at `sim_public_url` (`shared/simulatorApi.ts`; API_V2 section 4), so its own panel and this drawer change
the same world. Collapsed: a handle "Simulator · tap to open". Open:

- **Clock**: the big virtual time, `1x`, `10x`, `60x` and **Pause/Resume** (`POST /sim/control/clock {speed, paused}`),
  and **Jump to** a date and time (`{now}`). The state is read every **2 s** while open.
- **Make it happen**: four tiles (Rain, Traffic jam, Close a place, Busy crowd), each opening a small form:
  rain (day, from, to, rain / heavy rain / storm; default 11:00 to 14:00), traffic (day, from, to, a 1.1 to 3 slider
  shown as "Drives take 80% longer"), closure (a place of this trip, reason, the whole day), crowd (place, from, to,
  level). Each is one `POST /sim/control/...`.
- **Scenarios**: four cards from `GET /sim/scenarios` (Rain at noon, Landslide closes a stop, Someone lingers, Traffic
  jam) with **Start**. Start first puts the simulator clock on the trip day (07:30), starts a punctual traveller with
  this day's stops (`/sim/control/traveller`), then runs `/sim/control/scenario/{name}`. A thin line shows how far the
  clock is through that day (08:00 to 20:00). Pause and speed are the clock's buttons.
- **Follow this trip** (when no simulated traveller follows it) and **Reset world** (asks first).
- **Monitor** line: "Monitor last ran 20 s ago" from `GET /api/monitor/status` every 10 s.
- **Log**: the last 10 actions, newest first, with their virtual time.
- **Simulator key**: a password field, saved on this device only (`orbis.sim.key`), sent as `X-Sim-Token` on control
  calls. A 401 says "This simulator needs its key. Enter the simulator key below."
- **Open full simulator panel** (new tab) at the simulator's address (not in demo mode).
- Errors show in plain words under the control that failed. Every change refreshes the cards on the screen; the
  suggested change itself comes from the monitor loop (within seconds), not from the drawer.

## 7. Group screen (`#/group`, capability `groups`)

Purpose: plan one trip for several people. Screenshots: `group-start-*.png`, `group-members-*.png`. Code:
`app/src/screens/group/`, client `shared/groups.ts` (the existing group API with a Bearer token per member). No new
group endpoints.

**Start or join.** Two modes.

- **Start**: name, trip name (placeholder "Munnar with friends"), destination, start date and days. Calls
  `POST /api/trips`.
- **Join**: name and the 6-character code, typed in any case and with spaces (normalised). Calls
  `POST /api/trips/{code}/join`.
- Errors: "Enter your name so the others know who you are.", "Enter the 6-character trip code.", a wrong code gives
  "No trip has the code X", otherwise "That did not work. Try again.".

**Group view.**

- `GET /api/trips/{code}` every **10 s**.
- The trip code, and the invite link (`?trip=CODE`; in demo mode `?mock=1&trip=CODE`) shared with the system share
  sheet ("Join my Orbis trip", "Join my trip with code X"), else Copy.
- Members, with an "Organiser" tag and a fit bar: "N stops for Name", plus " · a day with nothing they like" when not
  served.

**My preferences.**

- Up to 5 interests, with at most 2 starred: "What do you enjoy? Star up to two favourites."
- Pace: Relaxed, Balanced or Packed. Budget per person (₹), default 4000.
- Saved with `PUT /api/trips/{code}/members/{member_id}/preferences`; failure says "Your preferences were not saved.".

**Plan together** (organiser only).

- Calls `POST /api/trips/{code}/plan`. The plan becomes the current trip (kind `group`), is saved to My trips, and
  Itinerary opens.
- The button then reads "Plan again for everyone". Others see "The organiser plans once everyone has joined." or
  "Open the group plan".

**Storage.**

- Each membership is stored under `orbis.trip.{CODE}`: code, member id and token.
- The group last looked at is stored under `orbis.group.current`.

## 8. More screen (`#/more`)

Screenshots: `more-*.png`, `more-permissions-*.png`. Code: `app/src/screens/more/MoreScreen.tsx`.

**My trips.**

- Trips planned or joined on this device, newest first: the title, then "Just me" or "Group trip CODE", "saved
  <date>", and "open now" for the current one. **Open** and **Remove**.
- Remove asks "Remove from My trips?". It only forgets the trip on this device; the server copy stays.
- Empty: "Trips you plan or join on this device are listed here."

**Install Orbis** (hidden once installed).

- Chrome and Android: the button replays the saved install prompt; the result is "Installing…" or "Not installed. You
  can install it later from here.".
- iPhone: steps: "Open this page in Safari.", "Tap the Share button.", "Choose “Add to Home Screen”.".
- Otherwise: "Open your browser's menu and choose “Install app” or “Add to Home screen”.".

**Permissions.** Reading a state never asks for permission; asking happens only on a button press.

- **Location**: Allowed, Blocked, Not asked yet or Not supported, with **Allow**. "Used only while the Trip screen is
  open, to tell how late you are and to point Maps the right way."
- **Notifications** (with `push`):
  1. **Allow** asks for permission.
  2. Then `GET /api/push/key`.
  3. Subscribe with that VAPID key.
  4. Then `POST /api/push/subscribe` with the subscription JSON (`endpoint`, `keys`).
  - A 503 from the key call reads "Push notifications are not set up on this server." (a note, not an error).
  - The badge says "On" once subscribed.
  - On iPhone: "On iPhone this needs the installed app (iOS 16.4 or later)."
- **Keep screen on**: Supported or Not supported. No permission is needed.
- **Offline start**: Supported or Not supported.

**Mode** (with `mode`).

- "Now: Live" or "Now: Simulation", the same toggle as the top bar in a larger size (`data-testid="mode-switch"`), one
  sentence per mode, and the simulator's address with its status ("answering", "not reachable", or "checked when you
  switch to Simulation").
- Switching does not clear the simulated world; Reset world in the drawer does.

**Insights** (with `results`; `insights-*.png`). `GET /api/results`: up to three headline numbers as stat tiles (from
`headlines` when present, else the first flat section; `*_pct` keys shown as percentages), one bar chart of the
`*_pct` headlines (sage; `scratch_*` in orange), other flat sections as tables, and a line naming nested sections or
lists left to the evaluation report (Vinayak's `evaluation/results.json` has nested `summary`, `alns_tuning`,
`ranking_ablation` and a 30-row `trials` list). Previously: one table per section. On an error the card shows the
server's message (a 404 says "No evaluation results yet."). The demo data is marked "Example values, not real
results".

**Learning** (with `learning`). Three stat tiles from `GET /api/learning/summary` (trips seen, events, share from
simulation) and "Last learning run …" or "The nightly learning run has not happened yet."

**How Orbis works**: a card with **See how it works**, which opens `#/how` (the three intro cards).

**Server.**

- Address: "This site", or "None: demo data on this device".
- Health: "Working" or "Not reachable", from `GET /api/health`.
- Trips stored in: the `itinerary_store`.
- Features: on/off pills, plus the capability source.
- A link to the operator console `/console/` when the app is served by the backend (not in demo mode).

## 9. Device storage (local storage keys)

| Key | Value |
|---|---|
| `orbis.trips.v1` | My trips: `[{itinerary_id, title, created_at, kind: "solo" \| "group", trip_code?, member_id?, token?}]`, newest first |
| `orbis.trips.last` | the `itinerary_id` to reopen at start |
| `orbis.trip.{CODE}` | a group membership (shared/groups.ts) |
| `orbis.group.current` | the group code looked at last |
| `orbis.mock.start` | demo mode only: start date of the last demo plan, so a reload keeps its dates |
| `orbis.sim.key` | the simulator key (`X-Sim-Token`), this device only; also used by the simulator's own panel |
| `orbis.onboarded` | `"1"` once the welcome page or How it works was finished or skipped |
| `orbis.splash.seen` | sessionStorage: `"1"` once the splash played in this browser session |

Every read and write is wrapped: blocked or full storage means the app works without a saved list. At start the app
reopens `orbis.trips.last` (`GET /api/itineraries/{id}`); a 404 shows "This plan is no longer on the server." with
"Remove from My trips".

## 10. Demo mode (`?mock=1`)

Everything works offline from the mock files listed at the top. The planner always returns the Munnar example (16
stops, 3 days), moved to the chosen start date. Scenarios fire their event on the second step and finish on the
sixth. A sample group trip organised by "Anna" with a fixed code can be joined from any page. `window.orbisDemo.remoteEdit()` makes
the next edit hit a 409, to show the conflict dialog. Push is "not set up" in demo mode.

## 11. Offline, install and phones (PWA)

- The service worker (`app/public/sw.js`) precaches the app shell. It never caches `/api`, `/ws`, `/console`, `/docs`
  or `/health`, keeps at most 200 map tiles, and falls back to the cached page when offline.
- A new build shows "A new version of Orbis is ready." with Reload.
- Push messages are `{title, body, tag}`; tapping one brings an open Orbis window forward, or opens the Trip tab.
- Phones need HTTPS: see [`docs/PHONE_TESTING.md`](PHONE_TESTING.md).

Flutter equivalents: the HTTP cache must skip the same paths; use local notifications for push, `wakelock_plus` while
sharing location, and `geolocator` with the same 8 s throttle.

## 12. Behaviours that must match the web app (checklist)

- [ ] Five tabs; Group only with `groups`; unknown and hidden routes show Plan; a new tab starts at the top.
- [ ] Capabilities are read once; any failure means every flag is false; hidden features never throw.
- [ ] Mode chip never shows a wrong word first.
- [ ] Plain-language parse never plans; it fills only the given fields, highlights what is missing and lists assumptions.
- [ ] Plan form validation messages and defaults as in section 4; nothing invalid is sent.
- [ ] Planning has no client timeout; time-based hints; Cancel keeps every entry.
- [ ] Every edit sends `base_version`; 409 or a newer head (checked every 10 s) opens the Reload-only dialog.
- [ ] Undo snackbar for 8 s after every change; errors stay 12 s.
- [ ] Remove offers places that fit the gap; "Leave it removed" keeps the gap.
- [ ] Move up / Move down exist beside drag.
- [ ] Past trips are read-only with the banner.
- [ ] Polls run only while the app is visible: proposals 10 s, notifications 5 s, simulator state 2 s (drawer open) and
      3 s (sim clock), monitor status 10 s, mode 15 s, live 15 s,
      group 10 s, head 10 s.
- [ ] Location: only from a button press, foreground only, at most one position per 8 s, stops when the screen closes;
      the screen stays on while sharing.
- [ ] Navigate opens Google Maps directions to the stop's coordinates.
- [ ] Unknown proposal sources get "Suggested change".
- [ ] `?trip=CODE` opens Group with the code filled in; codes are normalised (case, spaces).
- [ ] My trips storage shape and keys as in section 9; Remove forgets only on this device; a missing trip offers removal.
- [ ] Permissions are asked only on a button press; a push key 503 is a note, not an error.
- [ ] Mode switch: tap the other segment, spinner at least 400 ms, toast; unreachable simulator = switched plus banner
      with Check again and Switch back to Live (no confirm dialog; changed in integration-v2 per docs/webapp/2_DESIGN.md).
- [ ] A missing mode `clock` falls back to the device clock; a 404 from notifications or check-up hides that card
      for the rest of the session without repeated requests (section 2).
- [ ] Every error message comes from the server envelope when there is one (section 3).
- [ ] No horizontal scrolling at 390 px; tap targets at least 44 px.

## 13. Acceptance suite

Run from `app/`. Each test starts what it needs and fails on any console error.

| Command | What it proves |
|---|---|
| `npm run test:e2e:mock` (`tests/flow-mock.mjs`) | the whole journey in demo mode at 390 px: plain-language plan → progress → itinerary → remove with replacement → Undo → history restore → scenario proposal → Apply → My trips after reload → past trip read-only |
| `npm run test:e2e:backend` (`tests/flow-backend.mjs`) | the same minimum journey against the real backend in demo settings (memory store, mock weather, canned recommender); skips if the backend cannot start |
| `npm run test:e2e:flow` (`tests/screens-mock.mjs`) | every screen's details (22 checks), including the simulator drawer and wide screens |
| `npm run test:e2e:shell` (`tests/shell.mjs`) | tabs, deep links, offline bar, capability gating (all off, old backend, groups and mode), the simulator-stopped warning, and the intro: splash once per session and skippable, welcome only on the first visit, How it works, never over `?mock=1` or `?trip=`, reduced motion |
| `npm run test:e2e:sim` (`tests/flow-sim.mjs`) | real backend + real simulator: plan, switch to Simulation, rain 11:00 to 14:00 from the drawer, the monitor's proposal appears, Accept makes a new version; a clock moved in the simulator shows in the app; with the simulator stopped the switch warns and nothing breaks |
| `npm run test:e2e:pwa` (`tests/pwa.mjs`) | built app served by the backend: service worker, installable, no `/api` in caches, offline reload, push message → notification |
| `npm run screens` (`tests/screenshots.mjs`) | regenerates `docs/screens/` |

`npm run test:e2e` runs them all (it builds the app first for the backend and PWA tests).
