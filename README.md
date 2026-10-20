# Oris
main project

## Fetch engine (POI ingestion)

Pulls POIs from OpenStreetMap (Overpass) and Wikidata for a bounding box, conflates duplicates
(exact ID, then 50 m + name similarity >= 0.4), categorises into the 10-category Orbis taxonomy
(rules first, optional Gemini fallback) and exports JSON for the recommender.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill GEMINI_API_KEY (and DATABASE_URL for --db)

# Demo run: fetch Munnar, write recommender-format JSON (responses cached in .fetch_cache/)
python -m fetch_engine.pipeline --region munnar --llm --out data/munnar_pois.json

# Re-run without internet (e.g. during the demo) using the cache from a previous run
python -m fetch_engine.pipeline --region munnar --offline --llm

# Persist to Supabase Postgres
python -m fetch_engine.pipeline --apply-schema
python -m fetch_engine.pipeline --region munnar --llm --db

# Tests (offline, no network/database needed)
python -m unittest tests.test_fetch_engine -v
```

Notes: `entry_cost` is exported as 0 and visit duration / indoor flags are per-category defaults
(OSM has no reliable data for them). Google backfill (`--google`) needs `GOOGLE_PLACES_API_KEY`.

## Backend pipeline (plan / replan API)

```bash
bash scripts/demo_backend.sh                                           # offline demo: plan -> rain -> replan
RECOMMENDER_MODE=canned WEATHER_MODE=mock uvicorn backend.app.main:app --port 8000   # API, Swagger at /docs
uvicorn recommender.main:app --port 8001                               # standalone recommender (optional)
pytest -q                                                              # all tests, offline
```
Endpoints and JSON shapes: `docs/API_CONTRACTS.md`. Settings: `.env.example`.

### If Overpass is down (HTTP 502/504)
The fetcher splits the OSM query into 7 small ones, tries 3 public servers with retries, and caches every
group that succeeded, so just re-run to retry the rest. A partial result is logged as `PARTIAL`.
```bash
python -m fetch_engine.pipeline --region munnar -v            # normal (uses cache <7 days old)
python -m fetch_engine.pipeline --region munnar --refresh     # force re-fetch
# Manual fallback: paste the printed query into https://overpass-turbo.eu -> Run -> Export -> raw OSM data (JSON)
python -m fetch_engine.pipeline --region munnar --print-query osm
python -m fetch_engine.pipeline --region munnar --osm-json export.json --out data/munnar_pois.json
# Wikidata equivalent: --print-query wikidata, run at query.wikidata.org, Download -> JSON, then --wikidata-json file.json
```
