#!/usr/bin/env bash
# Offline backend demo: plan a 2-day Munnar trip -> simulate rain (proposal) -> accept.
#
#   bash scripts/demo_backend.sh            # canned recommender + mock weather (no internet)
#   RECOMMENDER_MODE=live bash scripts/demo_backend.sh   # real Gemini call (needs GEMINI_API_KEY)
#
# Uses data/munnar_pois.json when present, else the curated sample recommender/data/pois.json.
set -euo pipefail

cd "$(dirname "$0")/.."

PORT="${PORT:-8000}"
API="http://127.0.0.1:${PORT}"

if [[ -x .venv/Scripts/python.exe ]]; then PY=.venv/Scripts/python.exe
elif [[ -x .venv/bin/python ]]; then PY=.venv/bin/python
else PY=python; fi

export RECOMMENDER_MODE="${RECOMMENDER_MODE:-canned}"
export WEATHER_MODE="${WEATHER_MODE:-mock}"

if [[ -z "${POI_DATA_FILE:-}" ]]; then
  if [[ -f data/munnar_pois.json ]]; then
    export POI_DATA_FILE=data/munnar_pois.json
  else
    echo "data/munnar_pois.json not found -> using the curated sample recommender/data/pois.json"
    export POI_DATA_FILE=recommender/data/pois.json
  fi
fi

echo "RECOMMENDER_MODE=$RECOMMENDER_MODE WEATHER_MODE=$WEATHER_MODE POI_DATA_FILE=$POI_DATA_FILE"

"$PY" -m uvicorn backend.app.main:app --port "$PORT" --log-level warning &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null || true' EXIT

for _ in $(seq 1 40); do
  curl -sf "$API/api/health" >/dev/null 2>&1 && break
  sleep 0.5
done
curl -sf "$API/api/health" >/dev/null || { echo "backend did not start on $API"; exit 1; }

show() { "$PY" scripts/show_itinerary.py; }

PREFS='{
  "region": "munnar",
  "preferences": {
    "destination": "Munnar", "start_date": "2026-11-03", "number_of_days": 2,
    "budget": 5000, "currency": "INR", "daily_start_time": "09:00", "daily_end_time": "18:00",
    "travel_mode": "driving", "interests": ["nature", "tea", "photography"],
    "preferred_categories": ["nature", "viewpoint", "museum"], "must_visit": ["Tea Museum"],
    "group_size": 2, "accessibility_required": false, "weather_condition": "clear"
  }
}'

echo; echo "== 1. POST /api/plan"
PLAN=$(curl -sf -X POST "$API/api/plan" -H 'Content-Type: application/json' -d "$PREFS")
echo "$PLAN" | show
ID=$(echo "$PLAN" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["itinerary"]["itinerary_id"])')
FIRST=$(echo "$PLAN" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["itinerary"]["days"][0]["visits"][0]["poi_id"])')

RAIN="{\"itinerary_id\": \"$ID\", \"day\": 1, \"start\": \"13:00\", \"end\": \"17:00\", \"completed_poi_ids\": [\"$FIRST\"]"

echo; echo "== 2. POST /api/simulate/rain (consent=false -> proposal, nothing stored)"
curl -sf -X POST "$API/api/simulate/rain" -H 'Content-Type: application/json' -d "$RAIN, \"consent\": false}" | show

echo; echo "== 3. POST /api/simulate/rain (consent=true -> applied)"
curl -sf -X POST "$API/api/simulate/rain" -H 'Content-Type: application/json' -d "$RAIN, \"consent\": true}" | show

echo; echo "== 4. GET /api/traces (stages recorded)"
curl -sf "$API/api/traces?limit=100" | show
