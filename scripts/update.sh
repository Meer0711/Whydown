#!/bin/sh
# Updates a running site: saves a copy, builds the new version, starts it and checks it.
# If the new version does not work, the old one comes back by itself.
#   Copy the new files over the old ones (keep .env and backups), then run:  ./scripts/update.sh
set -eu
cd "$(dirname "$0")/.."
compose="docker compose -f docker-compose.production.yml"
[ -f .env ] || { echo "There is no .env file here. Follow docs/GO-LIVE.md first."; exit 1; }

echo "1. Building the new version"
if docker image inspect whydown:latest > /dev/null 2>&1; then docker tag whydown:latest whydown:before; had_old=yes; else had_old=no; fi
$compose build || { echo "Building failed. Your site was not touched."; exit 1; }

echo "2. Saving a copy of the database"
$compose up --detach --no-build postgres backup
$compose exec -T backup sh /scripts/backup.sh || { [ "$had_old" = no ] || docker tag whydown:before whydown:latest; echo "No copy could be saved, so nothing was updated."; exit 1; }
copy="$(ls -1t backups/*.dump | head -n 1)"

echo "3. Starting the new version"
if $compose up --detach --no-build --wait && $compose exec -T api python -m whydown.check; then
  echo "Updated. The copy from before is $copy"
  exit 0
fi
echo "The new version does not work. Its last messages:"
$compose logs --tail 30 api worker || true
[ "$had_old" = yes ] || { echo "There is no earlier version to go back to."; exit 1; }
echo "4. Going back to the version and the data from before"
docker tag whydown:before whydown:latest
./scripts/restore.sh "$copy" --yes
echo "The earlier version runs again. Please report what went wrong."
exit 1
