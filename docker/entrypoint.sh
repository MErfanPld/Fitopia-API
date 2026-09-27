#!/bin/sh
set -e

echo "[entrypoint] preparing directories..."
mkdir -p /app/data /app/media /app/staticfiles /app/static

if [ "${REDIS_OPTIONAL:-true}" != "true" ] && [ -n "${REDIS_URL:-}" ]; then
  echo "[entrypoint] Redis required — brief wait..."
  sleep 2
fi

echo "[entrypoint] migrate..."
python manage.py migrate --noinput

echo "[entrypoint] collectstatic..."
python manage.py collectstatic --noinput

echo "[entrypoint] starting: $*"
exec "$@"
