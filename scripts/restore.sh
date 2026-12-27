#!/bin/sh
# Puts the database back to a saved copy. Everything added since that copy is lost.
#   ./scripts/restore.sh backups/whydown-20270101-030000.dump
set -eu
cd "$(dirname "$0")/.."
file="${1:-}"
[ -f "$file" ] || { echo "Say which copy:"; ls -1 backups/*.dump 2>/dev/null || echo "There are no copies in ./backups"; exit 1; }
compose="docker compose -f docker-compose.production.yml"
if [ "${2:-}" != --yes ]; then
  printf 'This replaces the whole database with %s. Type yes to go on: ' "$file"
  read -r answer
  [ "$answer" = yes ] || { echo "Nothing was changed."; exit 1; }
fi
$compose stop api worker
# Start from an empty database, so nothing newer is left behind. One transaction: all of it, or none of it.
$compose exec -T postgres psql -U whydown -d postgres -v ON_ERROR_STOP=1 \
  -c 'DROP DATABASE IF EXISTS whydown_restore' -c 'CREATE DATABASE whydown_restore'
$compose exec -T postgres pg_restore -U whydown -d whydown_restore --single-transaction --no-owner < "$file"
$compose exec -T postgres psql -U whydown -d postgres -v ON_ERROR_STOP=1 \
  -c 'DROP DATABASE IF EXISTS whydown_before' -c 'ALTER DATABASE whydown RENAME TO whydown_before' \
  -c 'ALTER DATABASE whydown_restore RENAME TO whydown'
$compose up --detach --no-build --wait api worker
echo "Done. The database from before is kept as whydown_before until the next restore."
