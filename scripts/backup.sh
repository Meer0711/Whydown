#!/bin/sh
# Copies the database into $BACKUPS. "daily" keeps running and makes one copy a day.
# Each copy is read back before it counts, and old copies go only after a new one succeeded.
set -eu
umask 077
folder="${BACKUPS:-/backups}"
keep_days="${KEEP_DAYS:-14}"

one() {
  name="$folder/whydown-$(date -u +%Y%m%d-%H%M%S).dump"
  if pg_dump --format=custom --file="$name.partial" && pg_restore --list "$name.partial" > /dev/null; then
    mv "$name.partial" "$name"
    find "$folder" -name 'whydown-*.dump' -mtime "+$keep_days" -delete
    echo "saved $name"
  else
    rm -f "$name.partial"
    echo "BACKUP FAILED" >&2
    return 1
  fi
}

mkdir -p "$folder"
if [ "${1:-}" != daily ]; then one; exit; fi
while true; do
  if one; then sleep 86400; else sleep 600; fi
done
