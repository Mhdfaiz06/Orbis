# Phase A report: curated place details + free live traffic (branch place-details-v1)

Spec: `docs/webapp/6_PLACE_DETAILS_AND_TRAFFIC_PROMPT.md`. Design cited in `backend/app/places/__init__.py` (Low, Tekler and
Cheah 2021, six stages; Piech et al. 2020, matching features and missing values; Roumeliotis et al. 2025, zero-shot LLM
taxonomy; Klinkhardt et al. 2021, OSM tags).

## Commits

| Commit | What |
|---|---|
| e18b4ef (integration-v2) | step 0: simulator panel script syntax error (a literal newline in the monitor tooltip string stopped the whole panel script; it was already broken on `lakshmi-v1`), plus a `node --check` test that fails on the old file |
| b70837c (integration-v2) | restored an escaped `\n` in the icon generator's SVG template (harmless, same output) |
| 0a8a2f8 | the two spec files in `docs/webapp/` |
| d502b45 | A1: `backend/app/places/` (all six stages, Google Place Details, Wikidata, cache, daily cap, service with 3 s budget, API) + tests |
| 9ff0343 | A2: review queue, console Places page, place details in the stop sheet, shared client + demo data, `places` capability |
| a6919c8 | A3: TomTom provider, shared live-traffic cap, `traffic_provider_degraded`, monitor re-check of legs ahead, `/api/providers` traffic entry, coverage script |

## What was built, per stage

1. **Procurement**: our stored record (OSM/Wikidata baseline), Google Places (New) Place Details by id or by Text Search
   (top result only, only within 300 m), Wikidata entity (website P856, phone P1329, coordinates P625). Field mask =
   exactly the spec's list. Raw payloads kept (`orbis_place_raw`). Bulk bounding-box recursion (`bbox_search`: split into
   four at the page cap, stop below 25 m) is a tested helper, not yet used by fetch_engine.
2. **Standardisation**: one `SourceRecord` / `CuratedPlace` shape; E.164 phones (+91 default), https URLs without tracking,
   address line + recognisable parts, Google and common OSM opening-hours forms into weekly periods. Unknown = null.
3. **Taxonomy**: Google type table → our stored category → fetch_engine OSM rules → strict trigram (≥ 0.95) → zero-shot
   Gemini with an enum-checked JSON reply (only when `GEMINI_API_KEY` is set and `PLACES_LLM` is not off). Out-of-enum
   answers are rejected; nothing found → `taxonomy_unmapped`. The same call tags safety, accessibility, monsoon risk
   (confidence `llm`).
4. **Matching**: exact id → distance (50 m, 100 m for large venues, hard cap 300 m) + token-sorted name trigram →
   same phone / website host as its own rule. Accept ≥ 0.75, ambiguous 0.5–0.75 (kept, flagged), reject below. Missing
   features stay None. No Random Forest (no labelled pairs). Every decision logged with its score (`match_log`).
5. **Unification**: authority per field (hours/phone/status: Google > website > OSM; fee/booking: website/web >
   Wikidata, never Google; name/address: Google > OSM > Wikidata, longest among equals); location = centroid of the two
   best tiers; union of tags and ids; conflicts kept with both values; material conflicts (open days differ, status)
   flagged.
6. **Verification**: Kerala bbox, every source within 300 m, phone parses, optional website check, hours sane, 24 h on a
   place of worship flagged, closed statuses flagged, fee non-negative, completeness 0–1.

Storage and freshness: `orbis_place_curated`, `orbis_place_raw`, `orbis_place_review`, `orbis_api_usage_daily` (RLS on).
Hours/status 7 days, contact/fee/booking 30 days, Google content ≤ 30 days (setting). Over the cap a cached record keeps
being served (expiry pushed one hour). API: `GET /api/places/{id}`, `POST .../refresh` and `.../review` (token),
`GET /api/places/review`, `GET /api/places/usage`; rate limited per client. App: place block in the stop sheet with source
tags, unknowns stated, Google attribution. Console: "Places" page with raw sources side by side, Approve / Edit.

Traffic: `TomTomProvider` (factor = live / free-flow, 15-minute cache, departure moved to the future, errors → planned time
with a warning), `TRAFFIC_DAILY_CAP` shared with Google (cache hits free), over cap → planned times and
`traffic_provider_degraded: true` in `/api/mode`, warning on `/api/providers`. Monitor in Live mode asks the provider about
legs still ahead (cached) and feeds slowed legs (≥ 5%) into the existing traffic impacts and decision score.

## Decisions (defaults picked, not asked)

- **Table names** have the `orbis_` prefix (`orbis_place_curated`, …) instead of the spec's `place_curated`: an existing
  safety test requires every table this schema creates to be `orbis_*` (shared Supabase database).
- **Stages 4–6 landed in A1** with the pipeline (the unify step needs them); A2 is the review queue and the UI.
- **Wikidata** added as a stage-1 source (the spec's three-source fixture needs it); `PLACES_WIKIDATA=off` disables it.
- **Same phone / website** is a match rule on its own (within 300 m), as the spec lists it, not just a bonus.
- **Entry fee from our curated overrides is not shown**: `data/overrides/munnar.json` is marked "estimates" and has no
  source URL, and P4 requires one.
- **Demo place details** (`?mock=1`) invent no contact data: example hours, the official Kerala Tourism site, everything
  else unknown, flagged `demo_data`.
- **A4 cut** (incidents, web search for fee/booking, learned crowd profile) per the spec's cut order, to keep time for
  Phase B (all must). Documented as future work below.

## Measured (10 Munnar places, local, no network)

| Mode | First open (median / max) | Cached open (median) | Google requests |
|---|---|---|---|
| base only (no key) | 0.5 / 1.1 ms | 0.09 ms | 0 |
| fake Google (fixture) | 1.2 / 2.6 ms | 0.15 ms | 20 (search + details per place), 0 on the second open |

Real latency is dominated by the two Google calls (not measured: no key). The 3 s budget answers from cache/base and
finishes in the background (tested).

## Not run, and why

| What | Why |
|---|---|
| Google Place Details on real places (P1 live) | `GOOGLE_PLACES_API_KEY` is empty in `.env` |
| TomTom on 5 real Kerala legs (P7 live) | no `TOMTOM_API_KEY`; `python scripts/tomtom_kerala_check.py` is ready (5 legs incl. two rural/ghat) |
| Postgres place store against Supabase | writes to the shared DB; memory store is tested, SQL is the same style as the other stores |
| Gemini taxonomy on real places | tests use fakes by rule; it runs when `GEMINI_API_KEY` is set (one call per curated place) |
| Google/TomTom terms re-check | not done from here: check Google Places caching/attribution terms (we cap Google content at 30 days, keep place ids, show "Some details from Google Maps.") and TomTom's terms for showing durations on a non-TomTom map |

## Keys you must supply (`.env` only)

- `GOOGLE_PLACES_API_KEY` (Places API (New), billing on; restrict to Places): place details.
- `TOMTOM_API_KEY` + `TRAFFIC_PROVIDER=tomtom`: live traffic (free tier).
- Optional: `PLACES_DAILY_CAP` (200), `TRAFFIC_DAILY_CAP` (2000). `WEB_SEARCH_PROVIDER` is not used yet (A4 cut).

## Acceptance P1–P9

| # | Result | Evidence |
|---|---|---|
| P1 sheet shows phone, website, today's hours, Google rating with source tags within 3 s | PASS with fakes / NOT RUN live | service test (fixture Google → phone, website, hours, rating with `google` provenance; 3 s budget test); app test shows the block with tags. Real Google not run (no key) |
| P2 OSM + Google + Wikidata merge into one record, conflicts listed | PASS | `test_athirappilly_three_sources_become_one_curated_record` |
| P3 unknown taxonomy flagged, not guessed | PASS | `test_taxonomy_unknown_is_flagged_not_guessed`, out-of-enum LLM answer rejected |
| P4 fee/booking only with a source URL | PASS | no source supplies a fee without a URL; app shows "Entry fee not known" and no Book button otherwise |
| P5 second open hits the cache | PASS | `test_first_open_runs_the_stages_second_open_hits_the_cache` (no extra call) |
| P6 over the daily cap the app works from cache | PASS | `test_over_the_daily_cap_the_cache_still_serves` |
| P7 tomtom gives factors on real legs or falls back with a visible note | PARTIAL | fallback, cap and note tested (`/api/mode` degraded, `/api/providers` warning); real legs not run (no key) |
| P8 no keys in repo, bundle or logs | PASS | git grep and built bundle scan clean; tests assert the key is not in responses, raw payloads, provider listing or the TomTom warning |
| P9 all new tests pass | PASS | pytest 926 passed; shared unit 43; app screens 23, shell 13; console 26 |

## Future work (A4, cut)

Traffic incidents (`TomTomIncidents.near(route)` → closure/accident/roadworks reasons), web search for fee/booking with
the substring check against the fetched page, `crowd_profile` from hours + holidays + our logged visits with
`crowd.source`, Random Forest matcher once 200 labelled pairs exist, using `bbox_search` in fetch_engine bulk runs.
