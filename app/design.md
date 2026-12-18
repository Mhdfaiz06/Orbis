# Orbis design system (design.md)

Locked design direction for the Orbis web app (and the later mobile app). Hallmark and any other tool must follow this file. Behaviour, logic, API calls, routes, tests and `?mock=1` stay untouched; only the view layer changes.

Product: Kerala trip planner with live navigation. The map is the hero. Feel: premium, calm, confident, rich, precise. Not a student project, not a generic dashboard.

## 1. Colour

The existing palette stays exactly as it is: **cream, beige, light grey, light green (sage), dark green, orange**. Two colours are added to it for contrast and a richer, premium feel: **navy `#1C2541`** and **teal `#5BC0BE`**. No gold, no violet, no other new hues.

### 1.1 Existing palette (unchanged)
| Token | Hex | Job |
|---|---|---|
| `page` (cream) | `#F7F2EB` | Page background |
| `surface` (beige) | `#EAE2D6` | Cards, inputs, sheets, skeleton base |
| `grey` | `#EEEEEE` | Disabled fills, neutral chips |
| `card` | `#FFFFFF` | Raised surfaces on cream, used sparingly |
| `line` | `#DDD3C4` | Hairlines on cream |
| `sage` (light green) | `#8B9A6E` | Brand green: selected chips and tabs (fill), progress, illustrations |
| `sage-deep` (dark green) | `#4B5A36` | Green text, links, icons on cream |
| `sage-soft` | `#E4E9D8` | Green tint: selected backgrounds, hover |
| `orange` | `#FF5A22` | The one primary action per screen (Plan, Start, Accept), Simulation state, attention badges. Fill only, text on it is dark |
| `orange-deep` | `#B8420F` | Orange as text or thin border on cream |
| `orange-soft` | `#FFE3D8` | Orange tint behind Simulation banners |
| `ink` | `#1F2A1C` | Body text on cream |
| `muted` | `#6B6458` | Secondary text |

### 1.2 The two added colours
| Token | Hex | Job |
|---|---|---|
| `navy` | `#1C2541` | Premium dark anchor: navigation banner and ETA bar, bottom dock, top headers, hero panels, dark mode surfaces, map chrome, route casing. It gives depth against cream and makes orange and green pop. |
| `navy-deep` | `#0B132B` | Darkest background in dark mode |
| `navy-soft` | `#27345A` | Raised surface on navy, hover on navy |
| `teal` | `#5BC0BE` | Contrast accent: the route line on the map, the live position and Live state, links and focus rings on navy, "proposed change" and "changes applied" highlights, data highlights |
| `teal-deep` | `#1B6F6D` | Teal as text or icon on cream |
| `teal-soft` | `#DDF3F2` | Teal tint: proposed-change backgrounds |

How the six hues work together: cream and beige are the calm paper, navy is the rich dark structure, green is the brand and selection colour, orange is the single call to action, teal is the cool contrast used for the route, live data and system proposals. Nothing else is introduced.

### 1.3 Status
| Token | On cream | On navy |
|---|---|---|
| `ok` | `#4F7A3A` | `#8FD19E` |
| `warn` | `#8A5A00` (the old `#B7791F` fails as text, 3.3:1) | `#F0B45A` |
| `danger` | `#B3382C` | `#FF8A7A` |

Status colours always come with an icon and a word, never colour alone.

### 1.4 Measured contrast (WCAG, computed)
On cream and beige: navy 13.6 / 11.8; ink on cream (existing) 13.4; sage-deep 6.7; teal-deep 5.3 (4.6 on beige); orange-deep 4.9; muted 5.3; danger 5.4; ok 4.5; warn `#8A5A00` about 5.
On navy `#1C2541`: cream 13.6; white 15.1; teal 7.0 (8.5 on navy-deep); orange 4.8 (5.9 on navy-deep, fine for large text and icons, use cream for small text); light sage `#B7C79A` 8.4; sage `#8B9A6E` 5.0; muted-on-navy `#A9B4CC` 7.3; ok 8.5; warn 8.2; danger 6.6.
Fills: navy text on teal 7.0; ink on orange 4.8; navy on sage 5.0. White on orange or sage fails, so text on those fills is dark.

### 1.5 Semantic use
- Live = teal. Simulation = orange (banner, chip "Sim 60x", frame).
- Proposed or pending change = teal (soft background, teal-deep text). Accepted = green check. Removed = muted strike. Moved = orange marker. Added = teal ring.
- Alerts: info teal, warning warn, danger red.
- Route: teal line with navy casing 2 px wider. Traffic overlays: slow = warn, heavy = danger.
- One orange filled button per screen at most.
- Themes: **light** (cream page, beige cards, navy text, navy used for banner/dock/headers) and **dark** (navy-deep page, navy cards, cream text; green, orange and teal as accents).

## 2. Typography
- One family: **Inter** (self-hosted, `@fontsource/inter`, works offline). Remove Fraunces so a serif and a sans are not mixed. Mono only for codes and the simulator clock.
- Scale: hero 40/44, h1 32/38, h2 24/30, h3 20/26, body 16/24, small 14/20, caption 12/16. Weights 400, 500, 600, and 700 for hero only.
- Headings are large with tight tracking (-0.02em). Tabular figures for times, minutes, distances, rupees.
- Line length 45 to 75 characters. One idea per heading.

## 3. Space, shape, depth
- Space scale 4, 8, 12, 16, 24, 32, 48, 64. Page padding 16 on phone, 32 wide. Content max 960.
- Radius: card 20, control 14, chip 999, sheet 28 (top corners).
- Three layers of depth: far (map), mid (sheets, cards), close (floating controls, dock, FAB). One light source from the top left. Shadows tinted navy (`rgba(11,19,43,.10/.18/.30)`), never grey.
- Navy surfaces get a 1 px inner highlight on the top edge. Cream pages use beige cards with a soft shadow.
- No gradients except one subtle navy-to-navy-deep depth gradient behind hero headers. Blur only on the dock (blur 16, 78% navy) and it must keep text contrast.

## 4. Navigation pattern
- Map first on every screen inside a trip. The Launch page (`#/`), the plan wizard (`#/plan/<step>`) and the preview (`#/preview`) have no dock: they have their own bottom action bar (spec 15 section 2).
- A floating **bottom dock** in navy (items: Explore, Trips, Navigate, Group, Profile; icon and label; selected = teal pill with navy icon), **56 px high, `bottom: 8px + env(safe-area-inset-bottom)`**, 16 px from the side edges. It shows only inside a trip (`#/map`, its sections, `#/nav`).
- **Dock auto-hide** (spec 15 6.1): on the full-screen map (and navigation) the dock slides down and fades out after **3 s** without interaction (translateY + opacity, 220 ms, ease-in) and comes back (220 ms, ease-out) on a tap on the map, a tap on the **grab pill** (28 x 6 px bar, 48 px target, label "Show menu"), a drag up from the bottom edge, or keyboard focus. On the trip's detail views it hides while the content scrolls down and returns on scroll up or at the top. It never hides while a text field, menu or modal is open, while the sheet is dragged, or while focus is inside it. Hidden = `inert` and `aria-hidden`; reduced motion = opacity only.
- **Draggable bottom sheet** with three snap points (peek 96 px, half, full), cream or beige in light mode. Content scrolls only at full height. Scroll position is preserved per screen.
- The main action button sits in the same spot on every screen: orange button full width in the sheet footer, or a round orange button above the dock.
- Back and close are top-left. Destructive actions are separate, never next to the primary action, shown as text in danger colour and confirmed.
- During navigation the dock hides; a navy turn banner sits at the top and a navy ETA bar at the bottom.

## 5. Components
- **Buttons:** primary (orange fill, dark text), secondary (navy fill with cream text on light; teal outline on dark), tertiary (text, sage-deep), destructive (danger text; filled only inside the confirmation). Minimum height 48. A disabled button shows a one-line reason next to it.
- **Inputs:** label above, helper below, errors explain the fix ("Pick a date from today onwards"). 52 px high, radius 14, 2 px teal focus ring.
- **Chips and selected states:** selected = sage fill, check icon, dark text. Unselected = outline.
- **Stop card:** thumbnail or category icon, name, time window, duration, source badges, drag handle. Locked and visited states are visible (lock icon, check).
- **Day timeline:** vertical line in navy at 30 percent, stop nodes in sage-deep, travel legs as dashed segments with minutes and traffic tag, "now" marker in orange.
- **Source badges:** small pill with the source and its age (Google, OpenStreetMap, Wikidata, Our data). Google data carries its required attribution.
- **Alert and reroute card:** navy card with an icon, reason line, effect line and action buttons: primary orange Apply, up to two secondary options, text button Keep my plan. At the bottom of the screen, never under the banner.
- **Changes applied sheet:** teal-soft header, grouped lists (Added, Removed, Moved, Re-timed), Undo and OK. Changed stops highlighted on the map for 10 s.
- **Route overview:** dashed straight teal lines from the current position through the remaining stops, numbered markers with ETA, edit mode with Add place, Remove, Reorder, and an orange Reroute button enabled when there are edits.
- **Loading, empty, error:** skeleton shimmer on beige; empty states have a small illustration, one sentence teaching what to do, and one action; errors explain the fix and offer retry.
- **Navigation banner:** navy, cream text, 32 px turn icon, distance in hero size, street name below. ETA bar shows arrival time, minutes, km, and a separate End button in danger text.
- **Mini-map (picture in picture, spec 15 5.3):** when the sheet is at half or full on a phone, the same live map shrinks to 132 x 176 px, radius 20, 2 px card border, float shadow, 16 px from the safe-area edges, below the top bar and above the sheet. Draggable anywhere in that area (pointer capture, clamped); a 48 px "Move mini-map" button (navy 80 %, top-left) offers the four corners; a 48 px Expand button (top-right) and a tap open the full-screen map, where a navy "Back to details" chip returns to the sheet. States: resting, dragging, menu open. The map credit stays visible.
- **Intensity slider (spec 15 step 4):** 48 px tall track (6 px line in grey, filled part sage-deep), 24 px thumb (card fill, 3 px sage-deep ring), ticks at 0/25/50/75/100 with the names Off, A little, Balanced, Mostly, Only this; beside it 48 px − and + buttons and a numeric field (16 px text). `role="slider"`, `aria-valuetext` ("70 percent, Mostly"), arrows step 5, Page Up/Down 20, Home/End. Focus ring 2 px teal-deep.
- **Stepper card (counter):** card fill, radius 20, card shadow; label (bold) and hint (muted); 48 px round − and + buttons (page fill, line border), the count in 20 px bold tabular figures; long press repeats; disabled − at the minimum in line colour.
- **Person-glyph row:** beige panel, glyphs 24 x 40 px in navy (adults), sage-deep with a cane (elders), teal-deep at 78 % (children) and 60 % (infants); above 12 it shows "+N". A screen-reader sentence says the same ("2 adults, 1 elder, 1 child").
- **Wizard chrome:** navy top bar (Back left, step name, Close right, 48 px buttons), a labelled stepper (numbered dots: navy = current, sage with a check = done, outline = to do), a bottom action bar with Back (outline) and Next (orange, the one filled button) and the reason in warn text above it when Next is disabled.
- **Why chip:** teal-soft fill, teal-deep border, ink text, 48 px tall, "Why: <first reason>"; tapping opens a small sheet with all reasons.

## 6. Map style (MapLibre)
- Muted, desaturated base map (warm light, or navy dark) so the teal route and the markers are the loudest things.
- Markers: navy discs with cream numbers and a sage ring (planned), sage check (visited), orange ring (next), teal ring (proposed). A selected marker scales 1.15 with one pulse.
- Simulation: vehicle marker orange with heading cone, orange "Sim 60x" chip. Live: vehicle marker teal.
- Events and alerts: translucent circles (danger for closure, teal for advisory, warn for weather) with an icon at the centre.
- Nothing decorative over the map during navigation.

## 7. Motion
All motion respects `prefers-reduced-motion` (replace with fades under 120 ms). Never block navigation. Respond within 400 ms or show progress.
- Durations: fast 140 ms, base 240 ms, slow 420 ms. Easing `cubic-bezier(.2,.7,.2,1)`; spring `cubic-bezier(.34,1.4,.5,1)` for sheets and pulses.
- **Pulse to confirm:** after Accept, Add or Save, the element pulses once (scale 1 to 1.04 to 1, 240 ms) with a fading teal ring.
- **Expand the same element:** card to sheet to full screen is one shared-element transition (position, size, radius), not a cut.
- **Crossfade icons with blur:** icon swaps crossfade over 180 ms with a 4 px blur at the midpoint.
- **Rubber band:** sheets and lists resist past the edge (40 percent of the overshoot) and spring back.
- **Reveal with masks:** headings, route and cards reveal with a clip-path mask from the bottom edge, staggered 40 ms.
- **Stage the focus:** when a card, alert or modal opens, the rest dims to 40 percent and the map eases to the relevant area.
- Map camera moves ease 600 ms; the vehicle glides between GPS or simulator ticks, no jumping.
- Progress: linear bar for known steps, skeletons for unknown.
- **Spec 15 motion:** wizard step slide in from the side, 240 ms (transform + opacity); person glyph pop, scale 0.8 to 1 with the spring, 200 ms; dock slide, 220 ms (ease-in out, ease-out back); mini-map shrink and expand, a 240 ms fade; preview change highlight, teal-soft background for 2 s. Under reduced motion all of these are fades of 120 ms or less.

## 8. UX rules (apply everywhere)
1. Main button in the same spot. 2. Labels above inputs. 3. Errors explain the fix. 4. Preserve scroll position. 5. Show progress. 6. Clear selected states. 7. Separate destructive actions. 8. Empty states teach. 9. Explain disabled buttons. 10. Readable line length.
Laws: Fitts (48 px minimum targets, important actions in thumb reach at the bottom), Hick (3 to 5 choices per step, progressive disclosure), Doherty (feedback under 400 ms).
**No dragging-only controls** (WCAG 2.2 SC 2.5.7): everything that can be dragged (sheet, mini-map, sliders, day-bar window edges, stop order) also works with taps: buttons, a menu, a number or time field, or keys. 48 px targets with at least 8 px between them.
Avoid: an eyebrow above every heading, tracked-capital labels, one coloured word in a headline, fake or cluttered dashboards, decorative stats, empty frames.

## 9. Accessibility
- Contrast as in 1.4. Focus ring 2 px teal-deep on cream, 3 px teal on navy, 2 px offset. Everything reachable by keyboard; icon buttons have labels.
- Targets 48 px; text scales to 200 percent without breaking; navigation readable in sunlight (light theme option with a high-contrast banner).
- Reduced motion honoured; nothing is conveyed by colour alone.

## 10. Tokens (`design/design-tokens.json`, then run `node scripts/gen-tokens.mjs`)
Keep every existing colour token and add these:
```json
{
  "color": {
    "navy": "#1C2541", "navy-deep": "#0B132B", "navy-soft": "#27345A",
    "teal": "#5BC0BE", "teal-deep": "#1B6F6D", "teal-soft": "#DDF3F2",
    "on-teal": "#1C2541", "on-navy": "#F7F2EB",
    "warn": "#8A5A00"
  },
  "color-dark": {
    "page": "#0B132B", "card": "#1C2541", "raised": "#27345A", "ink": "#F7F2EB", "muted": "#A9B4CC", "line": "#27345A",
    "ok": "#8FD19E", "warn": "#F0B45A", "danger": "#FF8A7A"
  }
}
```
Only `warn` changes among existing tokens (text contrast). Update the font token to Inter only. Update `shared/tokens.ts`, the generated `app/src/theme.css`, the map style, and every hard-coded colour found by grep.

## 11. Definition of done
- Every screen uses tokens only (no hard-coded hex outside the tokens file).
- Light and dark themes meet the contrast table in 1.4.
- Screenshots at 390 px width, light and dark, of: map home, place sheet, day plan, navigation, reroute card, changes applied, route overview, empty state, error state.
- Existing tests pass; behaviour unchanged; `?mock=1` works.
- Commits and PR show only Faiz as author, no Co-Authored-By, no Claude-Session, no Generated-with lines. No secrets, no `.env`, `*.db`, `node_modules`. Never use main, lakshmi, lakshmi-new, vinayakAS.
