#!/usr/bin/env bash
# Usage: ./start.sh            (PORT=8800 ./start.sh to change the port)
set -e
cd "$(dirname "$0")"
PORT="${PORT:-8787}"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use (is KEEL already running?). Try: PORT=$((PORT+1)) ./start.sh" >&2
  exit 1
fi
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -r requirements.txt
if [ ! -d web/node_modules ] || [ web/package-lock.json -nt web/node_modules/.package-lock.json ]; then
  (cd web && npm ci)
fi
(cd web && npm run build)
exec .venv/bin/uvicorn server.main:app --host 127.0.0.1 --port "$PORT" --timeout-graceful-shutdown 3
