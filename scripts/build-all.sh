#!/usr/bin/env bash
# Build both front ends so the backend can serve them: the traveller app at / and the operator console at /console/.
# Installs packages first when node_modules is missing. Usage: bash scripts/build-all.sh
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"

for name in dashboard app; do
  echo "== $name =="
  [ -d "$root/$name/node_modules" ] || npm --prefix "$root/$name" ci
  npm --prefix "$root/$name" run build
done

echo "Built: app/dist (served at /) and dashboard/dist (served at /console/)."
