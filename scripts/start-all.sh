#!/usr/bin/env bash
# Start the backend, the simulator and (optionally) the Cloudflare tunnel in the background, then print
# /api/health, /api/capabilities and /api/mode (docs/DEPLOYMENT.md section 5). Logs go to logs/*.log (git-ignored).
# Usage: bash scripts/start-all.sh [--demo] [--no-tunnel] [--quick-tunnel] [--tunnel-name orbis]
# Stop everything: kill $(cat logs/*.pid)
set -euo pipefail
cd "$(dirname "$0")/.."
DEMO=0; TUNNEL=named; NAME=orbis; PORT=8000; SIM_PORT=8100
while [ $# -gt 0 ]; do
  case "$1" in
    --demo) DEMO=1 ;;
    --no-tunnel) TUNNEL=none ;;
    --quick-tunnel) TUNNEL=quick ;;
    --tunnel-name) NAME="$2"; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
mkdir -p logs
if [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe
elif [ -x .venv/bin/python ]; then PY=.venv/bin/python
else PY=python3; fi

# SIM_* settings for the simulator from .env (it does not read .env itself); names only are printed
SIM_VARS=()
if [ -f .env ]; then
  while IFS='=' read -r key value; do
    case "$key" in SIM_URL|SIM_PUBLIC_URL|SIM_TIMEOUT_S) continue ;; SIM_*) SIM_VARS+=("$key=${value%\"}") ;; esac
  done < <(grep -E '^\s*SIM_[A-Z_]+=' .env | sed 's/^\s*//')
fi
SIM_VARS+=("SIM_BACKEND_URL=${SIM_BACKEND_URL:-http://localhost:$PORT}")
echo "Simulator settings: $(printf '%s\n' "${SIM_VARS[@]}" | cut -d= -f1 | sort -u | tr '\n' ' ')"

if [ "$DEMO" = 1 ]; then bash scripts/start-demo.sh > logs/backend.log 2>&1 & else bash scripts/start-real.sh > logs/backend.log 2>&1 & fi
echo $! > logs/backend.pid
env "${SIM_VARS[@]}" "$PY" -m uvicorn simulator.server:app --host 0.0.0.0 --port "$SIM_PORT" > logs/simulator.log 2>&1 &
echo $! > logs/simulator.pid
if [ "$TUNNEL" != none ]; then
  if command -v cloudflared >/dev/null; then
    if [ "$TUNNEL" = quick ]; then cloudflared tunnel --url "http://localhost:$PORT" > logs/tunnel.log 2>&1 &
    else cloudflared tunnel run "$NAME" > logs/tunnel.log 2>&1 & fi
    echo $! > logs/tunnel.pid
  else
    echo "cloudflared is not installed; no tunnel." >&2
  fi
fi

API="http://localhost:$PORT"
for i in $(seq 1 60); do curl -fs "$API/health" >/dev/null && break; sleep 1; done
curl -fs "$API/health" >/dev/null || { echo "The backend did not start; see logs/backend.log" >&2; exit 1; }
for i in $(seq 1 30); do curl -fs "http://localhost:$SIM_PORT/health" >/dev/null && break; sleep 1; done
echo "== /api/health ==";       curl -fs "$API/api/health"; echo
echo "== /api/capabilities =="; curl -fs "$API/api/capabilities"; echo
echo "== /api/mode ==";         curl -fs "$API/api/mode"; echo
echo "App: $API/   Console: $API/console/   Simulator panel: http://localhost:$SIM_PORT/"
