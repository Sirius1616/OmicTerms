#!/usr/bin/env bash

# Railway entrypoint for the frontend container: render the nginx config
# from environment, then run nginx in the foreground.
#
#   PORT              — Railway-assigned listen port (default 80)
#   BACKEND_UPSTREAM  — backend host:port on the private network
#                       (default "backend.railway.internal:8000")
set -e

LISTEN_PORT="${PORT:-80}"
BACKEND_UPSTREAM="${BACKEND_UPSTREAM:-backend.railway.internal:8000}"
TEMPLATE_DIR="$(cd "$(dirname "$0")" && pwd)"

export RAILWAY_LISTEN_PORT="$LISTEN_PORT"
export BACKEND_UPSTREAM="$BACKEND_UPSTREAM"

# Whitelist only the two placeholders: bare envsubst would also wipe nginx's
# own runtime variables ($host, $remote_addr, $uri) from the config.
envsubst '${RAILWAY_LISTEN_PORT} ${BACKEND_UPSTREAM}' \
  < "$TEMPLATE_DIR/nginx-railway.conf.template" \
  > /etc/nginx/conf.d/default.conf

exec nginx -g 'daemon off;'
