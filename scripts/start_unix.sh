#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d ".venv" ]; then
  python3.12 -m venv .venv
  .venv/bin/pip install -e ".[dev]"
fi

if [ ! -f "frontend/dist/index.html" ]; then
  (cd frontend && npm ci --no-audit --no-fund && npm run build)
fi

.venv/bin/alembic upgrade head
exec .venv/bin/uvicorn careeros.main:app --host 127.0.0.1 --port 8000
