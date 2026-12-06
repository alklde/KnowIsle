#!/usr/bin/env bash
# Back up Postgres and every Qdrant collection into ./backups/<timestamp>/.
# Postgres and Qdrant must be backed up together: a document row and its vectors
# are only consistent as a pair. Run from the repository root.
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

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DIR="${BACKUP_DIR:-$ROOT/backups}/$STAMP"
mkdir -p "$DIR"

PG_USER="${POSTGRES_USER:-knowass}"
PG_DB="${POSTGRES_DB:-knowass}"
echo "==> Postgres $PG_DB -> $DIR/postgres.sql.gz"
docker compose exec -T postgres pg_dump -U "$PG_USER" --clean --if-exists "$PG_DB" | gzip -9 > "$DIR/postgres.sql.gz"

QDRANT_URL="${QDRANT_BACKUP_URL:-http://127.0.0.1:${QDRANT_HTTP_PORT:-6335}}"
echo "==> Qdrant $QDRANT_URL"
collections="$(curl -fsS "$QDRANT_URL/collections" | jq -r '.result.collections[].name')"
for collection in $collections; do
  echo "    snapshot $collection"
  snapshot="$(curl -fsS -X POST "$QDRANT_URL/collections/$collection/snapshots" | jq -r '.result.name')"
  curl -fsS "$QDRANT_URL/collections/$collection/snapshots/$snapshot" \
    -o "$DIR/qdrant-$collection.snapshot"
done

# Keep a manifest so a restore can verify what was captured.
{
  echo "created_at=$STAMP"
  echo "database=$PG_DB"
  echo "collections=$collections"
} > "$DIR/manifest.txt"
sha256sum "$DIR"/* > "$DIR/SHA256SUMS"

echo "==> Done: $DIR"
echo "Copy this directory off-host; it contains user data and encrypted provider keys."
