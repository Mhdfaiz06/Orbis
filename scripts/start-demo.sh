#!/usr/bin/env bash
# Offline demo: the safe fallback when the internet or Supabase fails. No database, no Gemini, no live weather.
# These variables are set for this process only and win over .env (python-dotenv never overrides the environment).
# Usage: bash scripts/start-demo.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else PY=python3; fi

export ITINERARY_STORE=memory WEATHER_MODE=mock RECOMMENDER_MODE=canned RECOMMENDER_FALLBACK=canned

echo "Demo mode: memory store, mock weather, canned recommender. http://0.0.0.0:8000"
exec "$PY" -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
