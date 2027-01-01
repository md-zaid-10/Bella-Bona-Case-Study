#!/usr/bin/env bash
# Starts the app on a host. Mount one permanent disk at STORAGE_DIR; recordings, settings and ads are kept there.
set -euo pipefail
cd "$(dirname "$0")"
: "${APP_PASSWORD:?Set APP_PASSWORD: the app has no other login}"
: "${DATABASE_URL:?Set DATABASE_URL (Postgres)}"
: "${REDIS_URL:?Set REDIS_URL (Redis)}"
STORAGE="${STORAGE_DIR:-/storage}"
for d in data creatives; do
  mkdir -p "$STORAGE/$d"
  [ -e "$d" ] || ln -s "$STORAGE/$d" "$d"
done
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"   # one process: jobs run inside it
