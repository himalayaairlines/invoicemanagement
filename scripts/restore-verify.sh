#!/usr/bin/env bash
# Restores a backup set into the STAGING stack and checks it. Never run against production.
#   ./scripts/restore-verify.sh /path/to/backups 20270115T011500Z
# Requires the staging stack's .env.production (APP_ENV=staging) in the project directory.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=${1:?backup directory}; STAMP=${2:?backup timestamp}
set -a; . ./.env.production; set +a
if [ "${APP_ENV:-}" = "production" ]; then echo "Refusing: APP_ENV=production. Restore verification runs on staging only." >&2; exit 1; fi
COMPOSE="docker compose -f docker-compose.prod.yml --env-file .env.production"

( cd "$DIR" && sha256sum -c "backup-$STAMP.sha256" )

$COMPOSE stop api worker beat web
$COMPOSE up -d db
cp "$DIR/db-$STAMP.dump" "$BACKUP_DIR/restore.dump"
$COMPOSE exec -T db sh -c "dropdb -U $POSTGRES_USER --if-exists $POSTGRES_DB && createdb -U $POSTGRES_USER $POSTGRES_DB && pg_restore -U $POSTGRES_USER -d $POSTGRES_DB --no-owner /backups/restore.dump"
$COMPOSE run --rm --no-deps -T --user root -v "$DIR:/restore:ro" api \
  sh -c "rm -rf /data/documents/* && tar -xzf /restore/documents-$STAMP.tar.gz -C /data && chown -R afin /data/documents"
$COMPOSE up -d

echo "--- verification ---"
$COMPOSE exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At <<SQL
SELECT 'schema revision: ' || version_num FROM alembic_version;
SELECT 'invoices: ' || count(*) FROM invoices;
SELECT 'flight logs: ' || count(*) FROM flight_logs;
SELECT 'audit entries: ' || count(*) FROM audit_log;
SELECT 'documents in database: ' || count(*) FROM documents;
SQL
# Every document row must have its file, with the recorded checksum.
$COMPOSE exec -T api python - <<'PY'
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Document
from app.storage import get_storage, sha256
bad = 0
with SessionLocal() as db:
    docs = db.execute(select(Document)).scalars().all()
    for d in docs:
        try:
            if sha256(get_storage().get(d.storage_key)) != d.sha256:
                bad += 1; print("checksum mismatch:", d.id)
        except Exception as exc:
            bad += 1; print("missing:", d.id, type(exc).__name__)
print(f"documents checked: {len(docs)}, problems: {bad}")
raise SystemExit(1 if bad else 0)
PY
echo "Restore verified. Sign in to staging and open one invoice with its PDF to complete the check."
