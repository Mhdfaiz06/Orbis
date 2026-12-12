# Spec 11 — Google Places on a free budget: few calls, all the data, shown to the user, used in planning

Branch: `places-budget-v1`, created from the branch the current work is on (check `git branch -a` and `git log`; normally the newest of the stacked chain). Stacked PR against that branch.
Report: `docs/webapp/PHASE_G_REPORT.md`. Acceptance IDs: G1–G14.

## 0. Rules (unchanged)
- Commits and PRs show ONLY Faiz as author. No `Co-Authored-By`, no `Claude-Session`, no "Generated with Claude Code" lines.
- Never commit `.env`, keys, tokens, `*.db`, `node_modules`. Never print or log key values. New env vars go into `.env.example`, empty or with a safe default.
- Never use branches `main`, `lakshmi`, `lakshmi-new`, `vinayakAS`.
- Live, Simulation and `?mock=1` keep working. Without a Google key everything still works from free sources.
- Do not invent contact details. `WIKIDATA_USER_AGENT` is filled in by Faiz in his own `.env`; leave it empty in `.env.example`.

## 1. Why this change
Faiz has a Google Places key on the free tier. Goal: **get all the useful data about each place while spending as few Google calls as possible**, tell the user where each fact came from, and use those facts when ranking and scheduling.

Known facts to design around (verify each against the current Google Maps Platform price list and terms before coding, and write what you verified into the report):
- Billing is per SKU, and the **most expensive field in the field mask decides the SKU** of a Place Details request. Basic location and address fields are the cheap tier; opening hours, phone, website, rating and price level are in a higher tier with a **much smaller monthly free quota** (order of 1,000 free requests per month, versus about 10,000 for the cheap tier; India-billed accounts may differ). Reviews and atmosphere fields cost more again.
- The current daily cap (200 per day, about 6,000 per month) can exceed the free quota of the higher tier. **Replace it with monthly caps per tier**, set below the free quota.
- Google restricts how long its content may be cached (place IDs may be kept; most other content only for a limited time, commonly 30 days) and requires attribution when its data is displayed. Check the current terms and implement the limits as config with the safe value as default. Never store review text.

## 2. Step 0 — measure before changing
1. Read `backend/app/places/` (service, caps, sources, fields) and list the exact fields requested today and which SKU tier each belongs to.
2. Count calls made per action: opening one stop sheet, planning a 3-day trip, running the fetch engine. Record in the report.
3. Confirm what the scheduler and recommender currently read from place data (opening hours, status, rating, price, types, duration) and where it comes from.

## 3. Field policy (what we ask Google for)
Create `backend/app/places/fields.py` with named groups, each with its tier:
- **G0 identity** (place id, location): resolved by an IDs-only search or from our own data; no details call. Store the place id permanently.
- **G1 status** (business status, Google Maps link, display name): small, cheap-tier-or-pro.
- **G2 hours** (regular opening hours; current hours only for today's stops).
- **G3 quality** (rating, rating count, price level).
- **G4 contact** (phone, website): display only, fetched on demand only.
- **Never requested:** reviews, photos, atmosphere fields (editorial summary, dine-in etc.). Use the Google Maps link for those, and free sources for photos and descriptions (Wikipedia/Wikidata/Wikimedia, Pexels if added later).
The request builder takes only the groups that are **missing or expired** for that place and **needed** for the current purpose. A call never asks for a group we already hold fresh.

Free sources first, in this order, for every field they can supply: our data file, OpenStreetMap tags, Wikidata, Wikipedia. Google is asked only for what those lack and the plan or UI needs (typically hours, status, rating, price level, and on demand phone/website).

## 4. When Google is called (policy, in `backend/app/places/policy.py`)
Never in bulk. Never to enrich the whole candidate pool. Only these triggers:
1. **Plan commit:** when a trip is saved or started, for the stops actually in the plan: groups G1, G2, G3 if missing/expired.
2. **Day of travel:** once per stop per day for today's remaining stops: G1 status and current hours, only if older than the day-level TTL. Monitor closure checks reuse this and never call Google themselves more than once per stop per day.
3. **User opens a stop sheet:** show cached/free data immediately; fetch missing groups in the background only if the budget allows.
4. **User taps "Refresh details":** counts against the budget; rate limited (for example once per place per hour); disabled with an explanation when the budget is low.
5. **User adds a place** (overview editor, search): resolve the place id and fetch G1+G2 for that place only.
Rules for all triggers: dedupe by place id; single-flight (concurrent requests share one call); negative-cache "no match" for 30 days; 3 s budget with graceful fallback to cache (already built); priority when the budget is tight: active trip stops, then tomorrow's stops, then everything else is skipped (never fetched).
The fetch engine must not use Google for details. If Faiz wants Google in discovery, it is limited to IDs-only matching and capped; optional and off by default. Do not re-run the fetch engine against the live key in this task; if run at all, write to a new file and compare, never overwrite `data/*_pois.json`.

## 5. Budget and ledger (`backend/app/places/budget.py`)
- Table `orbis_places_usage` (month in Kerala time, tier, count, last_call_at) and `orbis_places_calls` (ts, place_id, groups, tier, trigger, status, ms), no secrets.
- Config (in `.env.example` with defaults well under the free quota): `PLACES_MONTHLY_CAP_HIGH` (default 700), `PLACES_MONTHLY_CAP_MID` (3500), `PLACES_MONTHLY_CAP_LOW` (8000), and a daily soft cap derived as monthly/30 × 2 so one busy day cannot burn the month. Hard stop at the cap: no call is made, cache/free data is used, and the reason is returned.
- `GET /api/places/budget` → per-tier used/cap, days left in month, and `paused: bool`. Include in `/api/providers`.
- The in-memory daily counter is replaced by the persisted ledger (survives restarts). Keep the per-request 3 s timeout.

## 6. Cache and provenance
- Table or columns per place per field group: value, `source` (google | osm | wikidata | wikipedia | data_file), `fetched_at`, `expires_at`, `confidence`.
- TTL config (defaults, never above the terms-allowed maximum you verified): hours 7 days, rating/price 30 days, status 1 day for today's stops else 7 days, contact 30 days. Place ids permanent.
- Expired data is still shown (marked "may be out of date") if the refresh was not allowed; it is never silently treated as fresh.
- Single merge function `unify_place(place_id) -> PlaceFacts` with a deterministic precedence: Google (fresh) > OSM > Wikidata > data file for hours/status/contact; Wikidata/Wikipedia for description and images; our data for geometry unless Google location differs by more than 150 m (then flag for review, do not overwrite silently).

## 7. Show it to the user
- Stop/place sheet: each fact shows a small source badge (Google, OpenStreetMap, Wikidata, Our data) and "updated N days ago". Google data carries the attribution Google's terms require (check the exact wording and placement).
- "Refresh details" button with state: ready, refreshing, rate-limited, paused (budget). When paused: one line "Live Google details are paused for this month. Showing saved details."
- A small usage line in settings/developer panel: "Google lookups this month: 312 / 700 (high tier)".
- Plan explanation chips use the data: "Opens 9:00–17:00 (Google, 2 days ago)", "Rated 4.3 by 1.2k people", "Closed permanently — removed".
- Stale or unverified hours show a visible "unverified" tag. Never show a fact as Google's if it is from another source.

## 8. Use it in scheduling and planning (`backend/app/places/planning_facts.py`)
Produce a `PlanningFacts` per stop and feed it to the existing recommender and scheduler through the current interfaces (do not rewrite them):
- **Opening hours → time windows.** Merge per precedence above; conflicts between sources are logged and the stricter window is used. If hours are unverified or older than TTL, the scheduler keeps a safety margin (default 30 min before closing) and the stop is tagged "unverified".
- **Business status.** Permanently closed → excluded from candidates and removed from plans via the monitor's `closure` impact (proposal, consent rule as before). Temporarily closed → blocked for the dates given or flagged.
- **Rating + count → ranking score.** Bayesian smoothing `(v*R + m*C)/(v+m)` with `C` the pool mean and `m` configurable (default 50), then a small configurable weight in the recommender score. No rating means neutral, not penalised.
- **Price level → budget preference** filter/penalty, only when the user stated a budget preference.
- **Types/categories → taxonomy and default visit duration** (existing), never overriding a user-set duration.
- **No invented data:** the Places API has no popular-times or visit-duration data; keep our own crowd model and say so in the docs.
- **Snapshot:** the plan stores the facts used (`place_data` with source and fetched_at). Replans reuse the snapshot unless a refresh happened; "What changed" (spec 10) lists when a refresh changed hours or status.
- Explainability: `why` text for each stop may cite the facts used.

## 9. API
- `GET /api/places/{id}/facts` → merged `PlanningFacts` with per-field source and age; never triggers a paid call by itself unless `?fetch=missing` and policy allows.
- `POST /api/places/{id}/refresh` → rate limited; returns the new facts or the reason it was refused (`rate_limited`, `budget_paused`, `no_key`, `no_match`).
- `GET /api/places/budget` as above.
- Old routes keep working. Mock mode returns fixtures including a stale one and a paused-budget state.

## 10. Tests
Backend (pytest):
- Field builder asks only for missing/expired groups; never requests reviews/photos/atmosphere; highest-tier field in the request matches the tier counted.
- Ledger persists across restart; monthly cap blocks calls; daily soft cap blocks bursts; month rolls over in Kerala time.
- Dedupe and single-flight: 20 concurrent requests for one place → one Google call.
- Triggers: planning a 3-day trip calls Google only for the plan's stops; opening 10 sheets of cached places calls nothing; the fetch engine makes no details calls.
- Negative cache and 3 s timeout fallback; no key → all paths work from free sources.
- Precedence and conflict handling in `unify_place`; location mismatch flagged, not overwritten.
- Planning facts: closed-permanently stop excluded; unverified hours add the margin; rating smoothing math on fixtures; no rating is neutral.
- TTL never exceeds the configured maximum; review text is never stored.
App (existing runner):
- Source badges and age render; Refresh button states (ready, rate-limited, paused); budget line; stale tag.
Run with a fake Google transport; do not spend real calls in tests. After tests, do one real check of at most 5 calls (Faiz's key) and record the ledger counts in the report.

## 11. Acceptance
- G1 A 3-day plan with 15 stops makes at most one details call per stop, none for unplanned candidates.
- G2 Re-opening the same stops the same day makes zero Google calls.
- G3 No request ever includes reviews, photos or atmosphere fields.
- G4 Monthly caps per tier enforced and persisted; `/api/places/budget` accurate after restart.
- G5 With budget exhausted or no key, the app still plans and shows saved/free data, with a clear message.
- G6 Every displayed fact shows its source and age; Google attribution present.
- G7 Refresh button works, is rate limited, and explains when disabled.
- G8 Permanently closed place is excluded from new plans and proposed for removal from existing ones.
- G9 Opening hours from Google drive the schedule window; unverified hours add the safety margin.
- G10 Rating affects ranking through the smoothed score and is documented; no rating is not penalised.
- G11 Plans store the facts snapshot; replans reuse it; refresh changes are reported.
- G12 Cache TTLs respect the verified terms; place ids kept; no review text stored.
- G13 Fetch engine makes no Google details calls; `data/*_pois.json` not overwritten.
- G14 Authorship, no trailers, no secrets; earlier suites (P, U, S, V, W, M) still pass.

## 12. Phases and cut order
- Phase 1: step 0 measurements, `fields.py`, ledger and caps, persisted budget route (G3–G5).
- Phase 2: policy triggers, dedupe/single-flight, cache with provenance and `unify_place` (G1, G2, G12, G13).
- Phase 3: planning facts into recommender and scheduler, snapshot, monitor closure link (G8–G11).
- Phase 4: UI badges, refresh, budget line, tests, real 5-call check, report (G6, G7, G14).
Cut order if time runs out (cut last first): price-level filter, priority queue for tight budget, geometry mismatch flag, usage line in settings. Never cut: monthly caps, field policy, source badges, no-bulk rule.

Commit after each phase. Push `places-budget-v1`, open a stacked PR, and write `docs/webapp/PHASE_G_REPORT.md` (what you verified about tiers and terms with sources, call counts before and after, tests actually run, what was not verified).
