#!/usr/bin/env bash
# Everything that must pass before a change ships: unit tests, TypeScript build, and reproducible research.
set -e
cd "$(dirname "$0")"
source .venv/bin/activate
python -m unittest discover -s server -t . 
(cd web && npm run build)
if [ "$1" = "--research" ]; then
  python -m server.research
  python -m server.confirm
  python -m server.range_study
  python -m server.confidence_study
  python -m server.swing_study
  python -m server.crypto_study
fi
