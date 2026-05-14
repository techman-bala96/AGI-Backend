#!/bin/bash
# Postgres backup for AI Album. Set PGHOST, PGUSER, PGDATABASE, PGPASSWORD or use .pgpass.
set -e
BACKUP_DIR="${BACKUP_DIR:-./backups}"
mkdir -p "$BACKUP_DIR"
DATE=$(date +%Y%m%d_%H%M)
FILE="$BACKUP_DIR/album_$DATE.dump"
pg_dump -h "${PGHOST:-localhost}" -U "${PGUSER:-user}" -d "${PGDATABASE:-album_db}" -F c -f "$FILE"
echo "Backup written: $FILE"
# Retain last 7 days
find "$BACKUP_DIR" -name 'album_*.dump' -mtime +7 -delete 2>/dev/null || true
