# Orbis web app: design specification

Palette from Faiz's swatches: sage `#8B9A6E`, cream `#F7F2EB`, beige `#EAE2D6`, light grey `#EEEEEE`, accent orange `#FF5A22`.
Mood: calm, natural, warm paper and leaves, with one bright orange used sparingly for the thing to do next and for "Simulation". Not corporate teal, not neon.
Replaces the current teal tokens in `design/design-tokens.json`. Layout, navigation and the screen list in `docs/APP_SPEC.md` stay; this file changes how they look and move.

---

## 1. Colour

### 1.1 Your five colours and their jobs
| Token | Hex | Used for |
|---|---|---|
| `sage` | `#8B9A6E` | Brand colour: logo ring, selected chips and tabs (fill), map route line, progress, illustrations. **Not for body text on cream** (contrast 2.7:1) |
| `cream` | `#F7F2EB` | Page background |
| `beige` | `#EAE2D6` | Cards, inputs, sheets, skeleton base, dividers on cream |
| `grey` | `#EEEEEE` | Disabled fills, neutral chips, table stripes |
| `orange` | `#FF5A22` | The one primary action per screen (Plan, Accept), the Simulation state, attention badges. Fill only; text on it is dark |

### 1.2 Derived colours (added so text is readable)
| Token | Hex | Why |
|---|---|---|
| `ink` | `#1F2A1C` | Text. A green-black that sits well on cream |
| `sage-deep` | `#4B5A36` | Sage-family text, links, icons on cream (6.7:1) |
| `sage-soft` | `#E4E9D8` | Sage tint for selected backgrounds and hover |
| `muted` | `#6B6458` | Secondary text (5.3:1 on cream) |
| `orange-deep` | `#B8420F` | Orange as text or thin border on cream (4.9:1) |
| `orange-soft` | `#FFE3D8` | Orange tint behind Simulation banners |
| `card` | `#FFFFFF` | Raised surfaces over cream (use sparingly; beige is the default card) |
| `line` | `#DDD3C4` | Hairlines on cream |
| `ok` | `#4F7A3A` | Success |
| `warn` | `#B7791F` | Caution |
| `danger` | `#B3382C` | Error and closed |
| `on-sage` | `#1F2A1C` | Text on sage fills (4.9:1; white would be 3.0, so no white on sage) |
| `on-orange` | `#1F2A1C` | Text on orange fills (4.8:1; white would be 3.1) |

Measured contrast ratios (WCAG, computed): ink on cream 13.4; ink on beige 11.6; sage-deep on cream 6.7; muted on cream 5.3; orange-deep on cream 4.9; ink on sage 4.9; ink on orange 4.8; white on sage 3.0 (avoid); sage on cream 2.7 (decoration only).

### 1.3 `design/design-tokens.json` (replace the `color` block, keep the rest)
```json
{
  "color": {
    "ink": "#1F2A1C", "muted": "#6B6458",
    "page": "#F7F2EB", "card": "#FFFFFF", "surface": "#EAE2D6", "grey": "#EEEEEE", "line": "#DDD3C4",
    "sage": "#8B9A6E", "sage-deep": "#4B5A36", "sage-soft": "#E4E9D8",
    "orange": "#FF5A22", "orange-deep": "#B8420F", "orange-soft": "#FFE3D8",
    "ok": "#4F7A3A", "warn": "#B7791F", "danger": "#B3382C",
    "on-sage": "#1F2A1C", "on-orange": "#1F2A1C"
  },
  "radius": { "card": "16px", "control": "12px", "chip": "999px", "sheet": "24px" },
  "shadow": {
    "card": "0 1px 2px rgba(31,42,28,.06), 0 4px 14px rgba(31,42,28,.06)",
    "raised": "0 8px 28px rgba(31,42,28,.14)"
  },
  "motion": {
    "fast": "140ms", "base": "240ms", "slow": "420ms", "intro": "1600ms",
    "ease": "cubic-bezier(.2,.7,.2,1)", "spring": "cubic-bezier(.34,1.4,.5,1)"
  }
}
```
Then run `node scripts/gen-tokens.mjs` so `app/src/theme.css` and `shared/tokens.ts` regenerate (the build already checks they match). Update `shared/colours.ts` and any hard-coded teal (`#2B7A78`, `#DEF2F1`) with a repo-wide search.

Rules of use:
- One orange filled button per screen at most.
- Selected = sage fill with ink text, plus a check icon (never colour alone).
- Status colours always come with an icon and a word.
- Dark mode is out of scope for 18 Dec.

---

## 2. Type, space, shape

- **Headings:** Fraunces (soft serif, gives the travel-journal feel), weights 600, sizes 28 / 22 / 18. Self-host with `@fontsource/fraunces` (the app must work offline, so no Google Fonts links).
- **Body and UI:** Inter (`@fontsource/inter`), 400/500/600, base 16 px, line height 1.5. Replace IBM Plex Sans and Mono; keep a mono face only for codes (trip join code, times in the simulator).
- **Numbers** (times, minutes, rupees) use tabular figures (`font-variant-numeric: tabular-nums`).
- Spacing scale 4, 8, 12, 16, 24, 32, 48. Page padding 16 (phone), 32 (wide). Content max width 960.
- Cards 16 px radius, beige background, soft shadow; controls 12 px; chips fully round; bottom sheets 24 px top corners.
- Minimum tap target 44 px.
- Icons: one stroke set (1.75 px stroke, rounded), sage-deep by default. Existing `shell/icons.tsx` is reused and restyled.

## 3. Logo and brand
- **Mark:** a circle ring in sage (the orbit) with a small orange dot sitting on the ring (the traveller). Built as inline SVG, 3 shapes, so it can animate.
- **Wordmark:** "Orbis" in Fraunces 600, ink.
- **Tagline:** "Trips that adapt to the day." (short, plain.)
- Favicon and PWA icons: the ring and dot on a cream rounded square (192, 512, and a maskable 512 with safe padding). Update `public/icons/icon.svg`, `manifest.webmanifest` (`theme_color` sage-deep, `background_color` cream).

---

## 4. Layout and navigation

Keep the structure from `docs/APP_SPEC.md` section 1:
- Phones: top bar (56 px), content, bottom tab bar (64 px) with five tabs. From 768 px: a left rail (96 px) replaces the bar.
- Tabs: Plan, Itinerary, Trip, Group (when `groups`), More. Active tab: sage-soft pill behind the icon, label in sage-deep, 2 px orange dot above the icon only when the tab has something new (a proposal on Trip).
- Top bar: logo mark and "Orbis" on the left, **mode toggle** on the right (section 6), offline notice below when offline.
- Page transitions: tab content fades and rises 8 px over `base`. Back and forward follow the hash (existing behaviour).
- Wide screens (1280): content centred, Itinerary shows list and map side by side.

---

## 5. Intro and onboarding

### 5.1 Splash (first load of each session, max 1.6 s)
Cream screen. The ring draws itself (SVG stroke-dashoffset, 700 ms), the orange dot travels once around the ring (600 ms), the wordmark and tagline fade in (300 ms), then the screen lifts away. Tap anywhere or press a key to skip. Shown once per browser session; skipped when the app opens from the installed icon after the first run (use `sessionStorage` flag). With reduced motion: static logo for 600 ms, then a fade.

### 5.2 Welcome (first visit ever, route `#/welcome`)
Full-screen hero on cream with a soft sage shape and a beige hill silhouette at the bottom (inline SVG, no photos needed).
- Headline (Fraunces 32): "Plan once. Orbis adapts when the day changes."
- Sub (Inter 16): "Rain, closures and traffic are checked for you, and changes are only made when you say yes."
- Primary orange button: "Plan a trip". Secondary text button: "See how it works" (opens onboarding). Tertiary link: "Try the demo" (loads `?mock=1`).
- Small footer line: "Munnar, Kerala" with a pin icon.

### 5.3 How it works (3 cards, swipe or Next, skippable)
1. "Tell us what you like" (illustration: chips and a pencil): describe the trip in your own words.
2. "Get a day-by-day plan" (illustration: route line across a map): opening hours, travel time and weather are already worked in.
3. "Stay on track" (illustration: a rain cloud and a suggested swap card): when something changes, Orbis suggests a fix and you choose.
Dots at the bottom (sage), "Skip" top right, last card button "Start planning" (orange). Remember completion in `localStorage` (`orbis.onboarded`). The same three cards are reachable from More, "How Orbis works".

Illustrations: simple flat SVG in the five colours (sage shapes, beige paper, one orange accent). Claude Code draws them inline; no stock images.

---

## 6. Mode toggle (Live and Simulation)

Always visible, top right.
- A two-segment pill: **Live** | **Simulation**. Selected segment: Live = sage fill, Simulation = orange fill, both with ink text and a small icon (signal bars for Live, flask for Simulation).
- Tap the other segment to switch. While switching: the pill shows a spinner, 400 ms minimum, then confirms with a short toast ("Simulation mode. Time and weather now come from the simulator.").
- If the simulator is unreachable: still switches, then an orange-soft banner under the top bar: "The simulator is not reachable at <address>. Checks are paused until it is." with "Check again" and "Switch back to Live".
- In Simulation: an orange 3 px line under the top bar across all tabs, an orange-soft strip on Trip showing "Simulated time: Sat 19 Dec, 11:30 · 60x", and the position source reads "Simulated traveller".
- On More: a larger card with the same toggle, one sentence per mode, and the simulator address and status.
- Hidden when the server has no `mode` capability. In demo (`?mock=1`) it still works against the mock runtime.

## 7. Simulator control (in the app)

Shown on Trip when mode is Simulation and the server reports `sim`. A bottom sheet "Simulator" (collapsed handle labelled "Simulator · tap to open"), contents:
- **Clock:** big simulated time, speed buttons 1x, 10x, 60x, Pause, and a time picker to jump.
- **Make it happen** (2 by 2 tiles with icons): Rain, Traffic jam, Close a place, Busy crowd. Each opens a small form (from/to time, a place picker for closures, a factor slider for traffic).
- **Scenarios:** four cards (Rain at noon, Landslide closes a stop, Someone lingers, Traffic jam) with Start, Pause, Stop and a progress line.
- **Reset world** (text button with confirm).
- **Log:** the last 10 actions with times.
- **Open full simulator panel** (external link icon). That page is Lakshmi's panel; give it the same palette: restyle `simulator/panel.html` with the same tokens (cream page, beige cards, orange primary).
- Errors in plain words, shown inline under the control that failed.

---

## 8. Screens (what changes in each)

### Plan
- Greeting line "Where to next?" (Fraunces 28), under it the plain-language box as a large rounded beige card with a sparkle icon and the placeholder "Two days in Munnar, family of four, tea and waterfalls, around ₹8000".
- "Fill the form" is a sage button. Under it the form as grouped cards: When and how long, Who and budget, What you enjoy (chips), Must-see places, Getting around.
- Interest chips: beige, selected sage with check. Stepper controls for days and people.
- Sticky bottom bar on phones with the single orange "Plan my trip" button; summary text to its left ("2 days · 2 people · ₹15,000").
- While planning: full-card progress with three steps lighting up in turn ("Choosing places", "Planning the days", "Checking weather and hours"), a looping route-line animation. Never a blank spinner.

### Itinerary
- Header card: trip title, dates, total travel and cost, weather strip (small icons per day).
- Day tabs as a horizontal scroll of pills; the active pill is sage.
- Stops as a vertical timeline: time on the left (tabular), a sage dot and line, the stop card on the right (name, category icon, duration, entry fee, a small badge for "Closes 17:00", "Rain risk", "Busy at 11:00", "Provisional"). Travel legs between stops as a thin dashed segment with "18 min by car" and, when traffic changed it, an orange "+25% traffic" chip, and "learned from N drives" when applicable.
- Drag to reorder (existing dnd-kit), swipe or long press for the stop menu.
- Map (Leaflet): beige-toned tiles if available (otherwise standard with a cream overlay), sage route line 4 px, numbered pins in sage with ink numbers, the current stop in orange.
- Changes are shown as a diff sheet (added green, removed red with icon and words) with "Keep" and "Apply".

### Trip
- Top card "Next stop" with the place, planned arrival, ETA and "On time" (sage) or "12 min behind" (orange).
- **Suggested change** cards (from the monitor): reason in one sentence, the "why now" line, what moves, and two buttons: Accept (orange) and Decline (text). A new one slides in from the top with a soft bounce and the Trip tab gets its orange dot.
- Check-up and Notifications cards (when the server has them).
- Simulator sheet (section 7) when in Simulation.

### Group
- Start group or join with a code. The code is shown in a large mono tile with a Copy button and a share sheet link `?trip=CODE`.
- Members as avatar chips (initials on sage-soft). "Merged preferences" shows "3 of 4 like tea" as small progress bars. Split and meet (when `split`): a two-column view for the sub-groups and the meeting stop in the middle in orange.

### More
- Cards: My trips, Install the app, Permissions (location, notifications), Mode, How Orbis works, Insights (when `results`), Learning (when available), About and server facts.
- Insights: three headline numbers as large tiles and one bar chart in sage and orange. Honest note when the numbers are placeholders.

### Recommended (Discover), only when `discover: true`
A horizontally swiping card stack "Recommended for you": photo-less cards with category icon, name, one-line reasons ("4.6 on Google from 12,400 reviews"), badges (season, hazard), and "Add to trip". One card in five is marked "Hidden gem". Appears as a sheet after planning and on the Itinerary tab.

---

## 9. Components
Buttons (primary orange, secondary sage-soft with sage-deep text, text), chips, stepper, segmented control, cards, bottom sheet, toast, banner (info sage-soft, warning orange-soft, error with danger icon), skeleton loaders (beige shimmer), empty states (a small illustration, one sentence, one action), tab bar and rail, timeline row, stat tile, progress steps, toggle pill. Build each once in `app/src/ui/` and reuse. Focus ring: 3 px orange-deep outline offset 2 px on every focusable element.

## 10. Motion (CSS only, no animation library)
| What | Spec |
|---|---|
| Page change | opacity 0 to 1 and translateY 8 px to 0, `base`, `ease` |
| Buttons | press scales to 0.97, `fast` |
| Chips | select scales 1.04 then 1, `base`, `spring`, check icon draws in |
| Sheets | slide up `slow`, backdrop fade `base` |
| New proposal card | slide down and settle with `spring`, once |
| Stop cards | stagger fade-up 40 ms apart on first show of a day (max 8) |
| Timeline dot | fills sage as a stop becomes "current"; the current stop pulses softly (2 s, ends after 3 pulses) |
| Mode switch | pill thumb slides `base`; the 3 px line under the top bar wipes in from the left (orange) or out (live) |
| Loading | beige skeleton shimmer 1.4 s; planning steps light in sequence |
| Splash | section 5.1 |
Use `transform` and `opacity` only. All motion respects `@media (prefers-reduced-motion: reduce)`: replace with instant changes or a plain fade of `fast`.

## 11. States every screen must have
Loading (skeleton), empty (illustration and action), error (plain sentence from `ApiError`, a Retry button), offline (the existing dark bar restyled in ink on beige with an icon), and "feature not available on this server" (the feature simply does not appear).

## 12. Accessibility and performance
- WCAG AA for text; the table in 1.2 is the check. Do not use sage or orange as text colour on cream.
- Keyboard: every control reachable, visible focus; sheets trap focus and close with Escape.
- Labels on every input and icon button; live region for toasts and new proposals.
- Targets of 44 px; no information in colour alone.
- Fonts subsetted to Latin and `font-display: swap`; first load under 250 KB gzip for JS if possible; map and chart code loaded when first needed; images are SVG only.
- Lighthouse mobile: Performance 80+, Accessibility 95+, PWA installable.

## 13. Files to change (starting points)
`design/design-tokens.json`, `scripts/gen-tokens.mjs` (extend for shadow and motion groups), `app/src/theme.css` (generated), `app/src/app.css`, `app/src/screens/screens.css`, `app/src/ui/ui.css`, `app/src/shell/AppShell.tsx` and `icons.tsx`, new `app/src/shell/Splash.tsx`, `app/src/screens/welcome/Welcome.tsx` and `Onboarding.tsx`, new `app/src/shell/ModeToggle.tsx`, `app/src/screens/trip/SimulatorDrawer.tsx`, `app/src/screens/itinerary/TripMap.tsx`, `app/public/icons/*`, `app/public/manifest.webmanifest`, `simulator/panel.html`. Update `docs/APP_SPEC.md` and regenerate `docs/screens/` with `npm run screens`.
