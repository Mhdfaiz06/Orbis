#!/usr/bin/env bash
# Real use (phones, exhibition): settings come from .env (see the "Real use" block in .env.example).
# Applies the orbis_* schema first when ITINERARY_STORE=postgres and DATABASE_URL is set (idempotent, never drops),
# then serves the API (and the built front ends) on all interfaces, port 8000.
# Usage: bash scripts/start-real.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else PY=python3; fi

# Ask Python (which loads .env the same way the server does) whether Postgres is configured. The URL is never printed.
use_pg=$("$PY" -c "import os, backend.app.config; print('yes' if (os.getenv('ITINERARY_STORE') or '').strip().lower() == 'postgres' and (os.getenv('DATABASE_URL') or '').strip() else 'no')")

if [ "$use_pg" = "yes" ]; then
  echo "ITINERARY_STORE=postgres: applying the orbis_* schema"
  "$PY" scripts/apply_orbis_schema.py || { echo "Schema step failed; fix DATABASE_URL or use scripts/start-demo.sh." >&2; exit 1; }
else
  echo "Postgres not configured (ITINERARY_STORE/DATABASE_URL): itineraries stay in memory."
fi

echo "Starting Orbis on http://0.0.0.0:8000  (check /api/health for itinerary_store)"
exec "$PY" -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
