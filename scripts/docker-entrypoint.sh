#!/bin/sh
# Start the Album Intelligence API.
# When a persistent volume is attached (RAILWAY_VOLUME_MOUNT_PATH, or DATA_DIR), uploads,
# template sets and Video Studio files are stored on it through /app/storage and /app/var.
set -e

DATA_ROOT="${RAILWAY_VOLUME_MOUNT_PATH:-${DATA_DIR:-}}"
if [ -n "$DATA_ROOT" ]; then
  mkdir -p "$DATA_ROOT/storage" "$DATA_ROOT/var"
  for name in storage var; do
    if [ -d "/app/$name" ] && [ ! -L "/app/$name" ]; then
      cp -rn "/app/$name/." "$DATA_ROOT/$name/" 2>/dev/null || true
      rm -rf "/app/$name"
    fi
    ln -sfn "$DATA_ROOT/$name" "/app/$name"
  done
else
  mkdir -p /app/storage /app/var
fi

# Database tables are created/migrated by the app on startup (lifespan).
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*"
