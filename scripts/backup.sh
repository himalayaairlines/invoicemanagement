#!/usr/bin/env bash
# Nightly backup of the database and the document volume. Run from the project directory on the server:
#   ./scripts/backup.sh            (cron: 15 1 * * *)
# Writes to $BACKUP_DIR (from .env.production). Copy that directory off-site with the airline's backup tool.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env.production; set +a
COMPOSE="docker compose -f docker-compose.prod.yml --env-file .env.production"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
KEEP_DAYS=${KEEP_DAYS:-35}

# 1. Database: custom-format dump written inside the db container to the mounted backup directory.
$COMPOSE exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "/backups/db-$STAMP.dump"

# 2. Documents: tar of the private volume, taken through a short-lived container.
$COMPOSE run --rm --no-deps -T --user root -v "$BACKUP_DIR:/backups" api \
  tar -czf "/backups/documents-$STAMP.tar.gz" -C /data documents

# 3. Checksums, then prune old sets.
( cd "$BACKUP_DIR" && sha256sum "db-$STAMP.dump" "documents-$STAMP.tar.gz" > "backup-$STAMP.sha256" )
find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'db-*.dump' -o -name 'documents-*.tar.gz' -o -name 'backup-*.sha256' \) -mtime +"$KEEP_DAYS" -delete
echo "Backup $STAMP complete in $BACKUP_DIR"
