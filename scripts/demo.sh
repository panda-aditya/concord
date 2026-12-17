#!/usr/bin/env bash
# Full Concord demo from a clean clone: install, generate data, reconcile, record the audit log,
# verify it, then serve the API and the dashboard.
#
#   scripts/demo.sh              everything, then serve on http://127.0.0.1:3000
#   scripts/demo.sh --no-serve   stop after building (used to time the demo)
#   DEMO_AGENT=1 scripts/demo.sh also run the agent with the local model (needs Ollama running;
#                                the first run is slow while the model warms up)
#
# Needs: uv, Node.js 20+ and npm. Nothing here moves money or talks to Razorpay.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
OUT=".concord/demo"
DB="$OUT/runs.db"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
SERVE=1
[[ "${1:-}" == "--no-serve" ]] && SERVE=0

step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "demo: $1 is required ($2)" >&2; exit 1; }; }
fail() { echo "demo: $*" >&2; exit 1; }
# Exit 0 if something on this machine answers on 127.0.0.1:<port>.
listening() {
  uv run python -c "import socket, sys
s = socket.socket(); s.settimeout(0.5)
sys.exit(0 if s.connect_ex(('127.0.0.1', int(sys.argv[1]))) == 0 else 1)" "$1"
}
need uv "https://docs.astral.sh/uv/"
need npm "https://nodejs.org/"

start=$SECONDS

step "Install Python dependencies"
uv sync --quiet

step "Generate two synthetic months of data"
rm -rf "$OUT"
mkdir -p "$OUT"
uv run concord make-dataset --preset realistic --seed 42 --n 2000 --out "$OUT/realistic"
uv run concord make-dataset --preset hard --seed 7 --n 1000 --out "$OUT/hard"

step "Reconcile the realistic month and record it with its audit log"
if [[ "${DEMO_AGENT:-0}" == "1" ]]; then
  uv run concord match "$OUT/realistic" --db "$DB" --agent
else
  uv run concord match "$OUT/realistic" --db "$DB"
fi

step "Reconcile the hard month with the model server down (the run still completes)"
uv run concord match "$OUT/hard" --db "$DB" --llm-down

step "Verify every run's hash chain and replay it byte for byte"
# A checked assignment: if listing the runs fails, the script stops here (a failure inside a
# `for` list would be ignored and the demo would go on having replayed nothing).
runs="$(uv run python -c "from concord.store import SqliteStore; import sys; print(' '.join(r for r, _ in SqliteStore(sys.argv[1]).list_runs()))" "$DB" | tr -d '\r')"
read -r -a run_ids <<< "$runs"
(( ${#run_ids[@]} == 2 )) || fail "expected the 2 runs just recorded in $DB, found ${#run_ids[@]}"
for run in "${run_ids[@]}"; do
  uv run concord replay "$run" --db "$DB"
done

step "Build the dashboard"
if [[ ! -d web/node_modules ]]; then
  npm --prefix web ci --no-audit --no-fund
fi
npm --prefix web run build >/dev/null
echo "built web/.next"

echo
echo "Prepared in $((SECONDS - start))s."
if [[ "$SERVE" == "0" ]]; then
  exit 0
fi

step "Serve the API (127.0.0.1:$API_PORT) and the dashboard (127.0.0.1:$WEB_PORT)"
# Refuse ports that are taken: another API there would serve (and take reviews into) a
# different store while this script reported success.
for port in "$API_PORT" "$WEB_PORT"; do
  if listening "$port"; then
    fail "something is already listening on 127.0.0.1:$port; stop it or set API_PORT / WEB_PORT"
  fi
done
pids=()
cleanup() { for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; }
trap cleanup EXIT INT TERM
# Wait until our own process (still running) answers on its port.
await() {
  local pid="$1" port="$2" name="$3"
  for _ in $(seq 1 120); do
    kill -0 "$pid" 2>/dev/null || fail "the $name exited before it was ready"
    listening "$port" && return 0
    sleep 0.5
  done
  fail "the $name didn't start listening on 127.0.0.1:$port"
}
uv run concord serve --db "$DB" --port "$API_PORT" &
pids+=($!)
await "${pids[0]}" "$API_PORT" "API"
CONCORD_API="http://127.0.0.1:$API_PORT" node "$ROOT/web/node_modules/next/dist/bin/next" start "$ROOT/web" \
  -H 127.0.0.1 -p "$WEB_PORT" >/dev/null &
pids+=($!)
await "${pids[1]}" "$WEB_PORT" "dashboard"
echo "Dashboard: http://127.0.0.1:$WEB_PORT  (Ctrl+C to stop)"
# If either server stops, stop the other too (the EXIT trap) rather than serve half a demo.
set +e
wait -n "${pids[@]}"
status=$?
set -e
echo "demo: a server stopped (exit $status); stopping the other" >&2
exit "$status"
