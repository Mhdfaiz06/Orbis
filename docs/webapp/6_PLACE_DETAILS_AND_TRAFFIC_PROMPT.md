# 6 — Curated place details (6-stage conflation) + free live traffic (paste into Claude Code)

Branch from `integration-v2`: `git checkout -b place-details-v1`. Commits and PRs authored by Faiz only. NO Co-Authored-By, NO Claude-Session, NO "Generated with Claude Code" lines. Never commit .env, keys, tokens, *.db, node_modules. Do not touch branches main, lakshmi, lakshmi-new, vinayakAS. Do not print secrets.

Read first: `fetch_engine/` (pipeline.py, dedup.py, models.py, schema.sql, sources/*, enrichment/llm_categorize.py), `backend/app/services/poi_repository.py`, `backend/app/conditions/` (opening hours, crowd), `backend/app/traffic/providers.py`, `backend/app/monitor/`, `.env.example`.

## Source of the design (cite in code docstrings and the report)
- Low, Tekler, Cheah (2021), "An End-to-End POI Conflation Framework", ISPRS IJGI 10(11):779 — the 6 stages: (1) data procurement, (2) schema standardisation, (3) taxonomy mapping, (4) POI matching, (5) POI unification, (6) data verification.
- Piech et al. (2020), "Towards Automatic POI Matching", IJGI 9(5):291 — matching features and missing-value handling.
- Roumeliotis et al. (2025), zero-shot LLM classification — taxonomy step for leftovers.
- Klinkhardt et al. (2021) — OSM tag lists for bulk baseline.
Our team's literature survey committed to: OSM Overpass bulk baseline; Google Places only for selective enrichment; exact id match + 50 m PostGIS buffer + trigram name similarity; zero-shot LLM with constrained JSON for taxonomy and safety tagging; the 6-stage pipeline producing one "Unified Candidate Pool" for the scheduler. Follow that.

## What already exists (do not rebuild)
`fetch_engine` already does stage 1 (OSM, Wikidata, Google id/name/location/types only), part of stage 3 (rule categories + Gemini JSON batch with in-taxonomy validation), and part of stage 4 (dedup: trigram similarity + distance, PostGIS GiST + pg_trgm indexes). Missing: full schema, stage 5 unification rules, stage 6 verification, and ON-DEMAND enrichment at plan time.

## Build: `backend/app/places/` (new package, reuse fetch_engine modules where possible)

### Entry point
`PlaceDetailsService.get(poi_id, *, max_age=None) -> CuratedPlace`. Called when the planner or the LLM selects a place (and from the place sheet in the app). Flow: cache hit and fresh → return. Else run the 6 stages on that one place's candidate records, store, return. Never block planning: 3 s budget, on timeout return the cached/base record with `enrichment="pending"` and finish in the background.

### The 6 stages (module `pipeline.py`, one function per stage, each pure and unit-tested)
1. Procurement. Candidate records for one place: our stored OSM/Wikidata record; Google Places (New) Place Details by `google_place_id` (search by name+location if missing, take the top result within 300 m); official website page text if `websiteUri` exists; optional web-search snippets (see Web search). Request only the needed field mask: displayName, formattedAddress, location, types/primaryType, nationalPhoneNumber, internationalPhoneNumber, websiteUri, regularOpeningHours, currentOpeningHours, priceLevel, rating, userRatingCount, reservable, businessStatus, googleMapsUri. Keep raw payloads for audit (jsonb). For bulk Google fetches, use the paper's variable bounding-box recursion (split a box into four when results hit the cap, stop below 25 m).
2. Schema standardisation. One `CuratedPlace` model: id, name, names_alt, lat, lon, address (normalised, one line + parts if parseable), category, subcategory, phone (E.164, India default +91), website (https, strip tracking, lower-case host), opening_hours (structured weekly periods + `open_now` + special days), entry_fee {amount, currency, per, notes, source}, booking {url, required, source}, rating, rating_count, price_level, status, tags, safety/accessibility/monsoon_risk (from stage 3), per-field `provenance` {source, fetched_at, confidence}, `requires_verification` + reasons, `completeness` 0–1, `fetched_at`. Never invent a value: unknown stays null.
3. Taxonomy mapping. Order: exact map table (Google primaryType/types → our categories, OSM tag rules) → trigram/embedding match to taxonomy names with a high threshold (paper used cosine ≥ 0.95; start strict) → zero-shot LLM with an enum-constrained JSON schema (reuse `llm_categorize`). Validate output against the enum; invalid → keep original, set `requires_verification` with reason `taxonomy_unmapped`. The same LLM call tags: safety notes, accessibility, monsoon/landslide risk (enum + short text). Note: zero-shot accuracy in the paper averaged about 75% (range 64–86%), so rules first, LLM only for leftovers, and log LLM-assigned fields as `confidence: llm`.
4. Matching. Only among this place's candidate records. Rules in order: exact id match (place_id / osm_id / wikidata_id) → distance ≤ 50 m (PostGIS buffer; widen to 100 m for large venues, hard cap 300 m) AND name trigram similarity ≥ threshold → else strong secondary signals (same phone or same website host). Name compare after normalising (lower-case, token-sort, strip generic words like "temple", "beach" only for comparison). Score in [0,1]; ≥ accept, between → `requires_verification` (`ambiguous_match`), below → treat as different place. Missing attributes are marked (-1/None), not imputed (Piech's S3 strategy). If ≥ 200 labelled pairs exist later, train the Random Forest from the paper; until then rules only (no training data). Log every decision with its score.
5. Unification. Field-wise rules (Table 3 of Low et al.): authority ranking per field — opening hours/phone/status: Google > official website > OSM; entry fee/booking: official website/web search > Wikidata > Google (Google has no fee); name/address: highest-ranked source's value, longest string among equally ranked; location: centroid of the top-ranked sources; categories/tags/source ids: union; fetched_at: latest. Conflicts (e.g. hours differ) are kept in `conflicts[]` with both values and sources; the chosen value is the higher-ranked one, `requires_verification` only if the difference is material (open/closed on a day).
6. Verification. Programmatic checks: coords inside the Kerala bbox and within 300 m of every merged source; phone parses; URL well-formed (optional HEAD with 2 s timeout); hours sane (open < close, no 24 h on a temple unless sourced); status not CLOSED_PERMANENTLY; fee non-negative; completeness score. Failures → `requires_verification` + reason list. Review queue: `GET /api/places/review` (console page lists them with raw sources side by side; approve/edit writes an audit row). Verified fields get `confidence: verified`.

### Storage and freshness
Tables (add to the schema script): `place_curated` (poi_id pk, payload jsonb, requires_verification bool, completeness real, fetched_at, expires_at), `place_raw` (poi_id, source, payload jsonb, fetched_at), `place_review` (audit). TTL: hours/status 7 days, contact/fee/booking 30 days, taxonomy until re-run. Check Google's current Places terms on caching and display before shipping: keep Google content TTL ≤ 30 days, store `google_place_id` permanently, show attribution, and make the TTL a setting.

### Web search (booking link, entry fee, extra detail)
Provider interface `WebSearch.search(query) -> [{title,url,snippet}]` with adapters chosen by `WEB_SEARCH_PROVIDER` (none | brave | tavily | serpapi); key in `.env` only. Default `none`: then use only the official website from Google/Wikidata. Pipeline: query "<name> <town> entry fee tickets booking" → fetch the top official-looking result (same host as websiteUri, or .gov.in/.kerala.gov.in/known ticketing hosts) → LLM extraction with a strict JSON schema (fee, currency, booking_url, hours_note, source_url) → keep only values whose text appears in the fetched page (substring check) to prevent hallucination → provenance `web:<url>`. Honour robots/timeouts; max 3 fetches per place.

### Peak times
Google does not expose "popular times" through the Places API; do not fake it. Build `crowd_profile` from: curated opening hours, holiday/festival calendar already in `data/conditions`, category defaults, and our own logged visit/dwell data (aggregate arrivals per hour per place once users exist; show "estimated" in the UI). Feed it into the existing `conditions.crowd_level` and the planner's visit-time suggestion. Add `crowd.source` so the UI says "estimated from hours and holidays" vs "learned from visits".

### Cost and safety controls
Per-day request cap for Google Places and web search (`PLACES_DAILY_CAP`, default 200), counted in a table; over cap → serve cache/base record. Never call Google from the browser; key server-side only. Rate-limit `/api/places/*`. Log cost counters in the console.

### API
`GET /api/places/{poi_id}` (curated record + provenance + `stale`), `POST /api/places/{poi_id}/refresh` (token-protected), `GET /api/places/review`. Add to `shared/` TS client and mock data. UI: place sheet shows phone (tap to call), website, hours today with open/closed, fee, booking button, "last checked" and a small "unverified" tag when `requires_verification`.

## Traffic: free live provider (TomTom) + incidents
- `TomTomProvider` in `backend/app/traffic/providers.py` implementing `minutes(a, b, depart, base)` with the TomTom Routing API (traffic-aware, departAt, request both live-traffic and no-traffic travel times; factor = live / free-flow). 15-minute bucket cache like `GoogleProvider`; on any error log a warning and return base. Register `tomtom` in `TRAFFIC_PROVIDERS`, `make_provider`, `.env.example` (`TRAFFIC_PROVIDER=tomtom`, `TOMTOM_API_KEY=`), `providers.py` status endpoint.
- Daily cap (`TRAFFIC_DAILY_CAP`, default 2000) shared by Google/TomTom; over cap → fall back to learned or osrm and expose `traffic_provider_degraded` in `/api/mode`.
- Incidents: `TomTomIncidents.near(route_geometry)` using the Traffic Incidents API; map to monitor `TrafficImpact` reasons (accident, closure, roadworks) so the reroute popup says why.
- Monitor: every `MONITOR_INTERVAL_S`, for the legs still ahead, call the provider (cached) and compute new factors; emit a proposal when the existing decision score crosses the threshold.
- First test on 5 real Kerala legs (include rural ones). If live and free-flow times are equal on all legs, log "no live traffic coverage" and fall back to learned/simulated factors; report this in the final report.
- Check TomTom's current terms about showing its data with a non-TomTom map; we use only durations/incident text.

## Tests (must pass; no network in tests, inject fakes)
Unit: each stage with fixtures (Google JSON, OSM tags, Wikidata); phone/URL/hours normalisation; matching accept/ambiguous/reject; unification conflict rules; verification failures; cache TTL; daily cap; LLM output outside the enum is rejected; web extraction value not in page text is dropped. Provider: TomTom fake-HTTP success, error fallback, cap. Add a fixture-based end-to-end test: "Athirappilly Waterfalls" three source records → one curated record with provenance.

## Phases and cut order (freeze Mon 14 Dec)
1. (must, ~1 day) schema + stages 1–3 + Google Place Details + cache + API.
2. (must, ~1 day) stages 4–6 + review list + place sheet fields.
3. (must, ~0.5 day) TomTomProvider + cap + monitor re-check.
4. (nice) incidents, web search booking/fee, learned crowd profile, RF matcher.
If behind: ship phases 1–3; web search and incidents become documented future work.

## Acceptance
P1 Choose a place → within 3 s the sheet shows phone, website, today's hours, rating from Google, each with a source tag. P2 Same place from OSM+Google+Wikidata merges into one record; conflicts listed. P3 Unknown taxonomy → flagged for review, not guessed. P4 Fee/booking only appear with a source URL. P5 Second open hits the cache (no API call). P6 Over the daily cap, the app still works from cache. P7 `TRAFFIC_PROVIDER=tomtom` returns factors on real legs, or falls back with a visible note. P8 No keys appear in the repo, bundle or logs. P9 All new tests pass.

Final report: what was built per stage, what was cut, measured latency and request counts for 10 sample places, coverage result of the TomTom Kerala test, known limits (no popular times, fee/booking gaps, Google terms).
