#!/usr/bin/env bash
# Starts Postgres, Redis and the app. Run it again any time; your data stays.
set -euo pipefail
cd "$(dirname "$0")"
exec > >(tee run.log) 2>&1   # everything below is also saved in run.log

PY=""
for p in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(not (3,11) <= sys.version_info[:2] <= (3,14))' 2>/dev/null; then PY=$p; break; fi
done
[ -n "$PY" ] || { echo "Python 3.11 or newer is needed. Install it with: brew install python@3.13"; exit 1; }

NEW_ENV=0
[ -f .env ] || { cp .env.example .env; NEW_ENV=1; }

if command -v docker >/dev/null && docker info >/dev/null 2>&1; then
  echo "Starting Postgres and Redis with Docker ..."
  docker compose up -d --wait
elif command -v brew >/dev/null; then
  echo "Docker is not running, so using Homebrew for Postgres and Redis ..."
  brew list postgresql@17 >/dev/null 2>&1 || brew install postgresql@17
  brew list redis >/dev/null 2>&1 || brew install redis
  brew services start postgresql@17 >/dev/null; brew services start redis >/dev/null
  BIN="$(brew --prefix postgresql@17)/bin"
  for _ in $(seq 30); do "$BIN/pg_isready" -q && break; sleep 1; done
  "$BIN/psql" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='leads'" | grep -q 1 || "$BIN/createdb" leads
  # Connect through the local socket: it always reaches this Postgres, even if another one uses port 5432.
  export DATABASE_URL="postgresql://$(whoami)@/leads?host=/tmp" REDIS_URL="redis://localhost:6379/0"
else
  echo "Install Docker Desktop (docker.com) or Homebrew (brew.sh), then run this again."; exit 1
fi

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q -r requirements.txt

[ $NEW_ENV = 0 ] || echo "Tip: add your email and a free Groq key to the .env file, then restart."
if [ $# -gt 0 ]; then exec .venv/bin/python -m app.cli "$@"; fi
echo "Open http://localhost:8000 (map, company and outreach), http://localhost:8000/ads.html (ads) or http://localhost:8000/crm.html (CRM)"
exec .venv/bin/uvicorn app.main:app --port 8000 --reload --reload-dir app   # code changes are loaded by themselves
