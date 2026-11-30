#!/usr/bin/env bash

set -e
set -x

# Launch port: Railway assigns PORT per service; compose/local default 8000.
PORT="${PORT:-8000}"

# Let the DB start
python -m app.backend_pre_start

# Run migrations
alembic upgrade head

# Create initial data in DB
python -m app.initial_data

# Launch the API
exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT"
