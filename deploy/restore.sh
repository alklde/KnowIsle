#!/usr/bin/env bash
# Restore a backup produced by deploy/backup.sh. This overwrites current data.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
set -a
# shellcheck disable=SC1091
ENV_FILE="${ENV_FILE:-$ROOT/.env}"
if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi
set +a

DIR="${1:?usage: deploy/restore.sh backups/<timestamp>}"
PG_USER="${POSTGRES_USER:-knowass}"
PG_DB="${POSTGRES_DB:-knowass}"
QDRANT_URL="${QDRANT_BACKUP_URL:-http://127.0.0.1:${QDRANT_HTTP_PORT:-6335}}"

echo "==> Restoring Postgres (this replaces existing tables)"
gunzip -c "$DIR/postgres.sql.gz" | docker compose exec -T postgres psql -v ON_ERROR_STOP=1 -U "$PG_USER" -d "$PG_DB"

for snapshot in "$DIR"/qdrant-*.snapshot; do
  [ -e "$snapshot" ] || continue
  collection="$(basename "$snapshot" .snapshot)"
  collection="${collection#qdrant-}"
  echo "==> Restoring Qdrant collection $collection"
  curl -s -o /dev/null -X DELETE "$QDRANT_URL/collections/$collection" || true
  curl -fsS -X POST "$QDRANT_URL/collections/$collection/snapshots/upload?priority=snapshot" \
    -F "snapshot=@$snapshot"
done

echo "==> Restore complete; restart api and worker."
