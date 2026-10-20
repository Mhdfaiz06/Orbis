# API_CONTRACTS.md

Source of truth for JSON between modules. Change code and this file together.

## 1. Fetch engine → recommender (`data/<region>_pois.json`)
Array of:
```json
{"poi_id":"munnar_001","name":"Mattupetty Dam","category":"nature","description":"...",
 "latitude":10.1056,"longitude":77.1266,"visit_duration_minutes":90,"entry_cost":0,"indoor":false,"outdoor":true}
```
Categories: `historical, nature, religious, museum, adventure, wildlife, shopping, viewpoint, beach, leisure`.
`entry_cost` = 0 and duration/indoor are category defaults (not sourced).

## 2. Recommender (existing, `Trip planner llm`)
`POST /recommend` body: `{ "user_preferences": UserPreferences, "pois": [POI, ...] }` (FastAPI two-body form — keys are the parameter names).
`UserPreferences`: destination, start_date, number_of_days, budget, currency, daily_start_time, daily_end_time, travel_mode,
interests[], preferred_categories[], must_visit[] (poi names/ids), group_size, accessibility_required, weather_condition.
Response `RecommendResponse.recommended_places[]`: `poi_id, name, score_breakdown{interest_match 0-3, category_match 0-2, must_visit 0-2, poi_relevance 0-1, budget_match 0-1, weather_suitability 0-1}, recommendation_score, reason, mandatory`.
`POST /recommend-demo` reads `data/user_preferences.json` + `data/pois.json`, returns the scheduler-shaped list (`poi_id,name,recommendation_score,reason,mandatory`).
TODO: add `GET /health`, requirements.txt, `.env.example`.

## 3. Adapter: recommender → scheduler (`backend/app/services/pipeline.py`, to build)
For each recommended place join with POI data by `poi_id` and create scheduler `POI`:
`id=poi_id; location=Location(lat,lon); poi_type=MAP[category]; preference_score=recommendation_score; is_mandatory=mandatory; visit_duration_minutes; entry_cost; indoor; outdoor; opening_windows=default 09:00–18:00`.
`MAP`: historical→heritage, nature→nature, religious→temple (church/mosque if tagged), museum→museum, adventure→attraction, wildlife→nature, shopping→shopping, viewpoint→viewpoint, beach→beach, leisure→park.
`TripRequest` from UserPreferences (dates parsed, `weather_condition` → `WeatherCondition`).

## 4. Backend API (to build, `backend/app/api/`)
`POST /api/plan`
```json
{"preferences": { ...UserPreferences... }, "region": "munnar"}
```
→ `{"trace_id":"...","itinerary":{"days":[{"day":1,"visits":[{"poi_id","name","lat","lon","arrival","departure","travel_minutes","reason"}],"totals":{"cost","distance_km","travel_minutes"}}],"score":0.0,"version":1}}`

`POST /api/replan`
```json
{"itinerary_id":"...","disruption":{"type":"weather|closure|delay","poi_id":null,"start":"14:00","end":"17:00","severity":"high","weather":"rain"},"day":1,"consent":true}
```
→ same itinerary shape with `version+1`, plus `changes:[{"action":"removed|added|moved","poi_id","from","to"}]`.
Rules: completed/locked visits unchanged; `consent:false` returns a *proposal* only (no persistence).

`GET /api/pois?region=munnar` → POI list (for map). `GET /api/health` → `{status}`.
`POST /api/simulate/rain` → shortcut that builds the disruption for the demo.

## 5. Observability (see MONITORING.md)
`POST /trace`: `{"trace_id","span_id","parent_id","stage","component","status":"ok|error","started_at","duration_ms","input":{},"output":{},"meta":{}}`
`WS /ws/traces` streams the same objects.

## 6. Scheduler disruption (existing `Disruption` in `scheduling/models.py`)
Map API `disruption` → `Disruption` (check fields in `models.py` before wiring). `replan_trip(itinerary, disruption, pois, day_number)`.
