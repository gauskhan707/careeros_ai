#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d ".venv" ]; then
  python3.12 -m venv .venv
  .venv/bin/pip install -e ".[dev,browser]"
fi

if [ ! -f frontend/node_modules/.package-lock.json ] || [ frontend/package-lock.json -nt frontend/node_modules/.package-lock.json ]; then
  (cd frontend && npm ci --ignore-scripts --no-audit --no-fund)
fi
(cd frontend && npm run build)

.venv/bin/alembic upgrade head
exec .venv/bin/uvicorn careeros.main:app --host 127.0.0.1 --port 8000
