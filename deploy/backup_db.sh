#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/home/ubuntu/karma-bot"
DB_PATH="${APP_DIR}/karma.db"
BACKUP_DIR="${APP_DIR}/backups"
KEEP_DAYS=14

if [ ! -f "$DB_PATH" ]; then
  echo "DB not found: $DB_PATH" >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y-%m-%d_%H-%M)"
OUT_FILE="${BACKUP_DIR}/karma_${STAMP}.db"

"${APP_DIR}/.venv/bin/python" -c "
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close()
src.close()
" "$DB_PATH" "$OUT_FILE"

chmod 600 "$OUT_FILE"
find "$BACKUP_DIR" -type f -name 'karma_*.db' -mtime +"$KEEP_DAYS" -delete
echo "Backup OK: $OUT_FILE"
