#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-api}"

if [ "${AUTO_MIGRATE:-true}" = "true" ]; then
  echo "[entrypoint] running migrations..."
  alembic upgrade head
fi

if [ "$MODE" = "worker" ]; then
  echo "[entrypoint] starting arq worker..."
  exec arq app.workers.settings.WorkerSettings
else
  echo "[entrypoint] starting api..."
  exec uvicorn app.main:app --host 0.0.0.0 --port 8000
fi
