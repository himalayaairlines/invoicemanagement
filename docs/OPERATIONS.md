# Operations

`COMPOSE` below means `docker compose -f docker-compose.prod.yml --env-file .env.production`, run from
the application directory on the server.

## Backups

`scripts/backup.sh` writes three files to `$BACKUP_DIR` per run:

- `db-<timestamp>.dump`: PostgreSQL custom-format dump (all data, including audit and workflow history)
- `documents-<timestamp>.tar.gz`: the private document volume (invoice PDFs, Finance export files)
- `backup-<timestamp>.sha256`: checksums of both

Schedule it nightly (for example `15 1 * * *`) and copy `$BACKUP_DIR` off the server with the airline's
backup tool. Local sets older than 35 days are pruned (`KEEP_DAYS`). The database and document backups of
one run belong together: restore them as a pair.

If documents are in S3-compatible storage, the tar step does not apply; rely on bucket versioning and
replication instead, and still back up the database.

Retention period, off-site location and recovery time and point objectives are airline decisions
(see ACCEPTANCE.md).

## Restore verification on staging

Run after the first production backup, then at least quarterly, and before any upgrade that includes a
migration.

```
./scripts/restore-verify.sh /path/to/backups <timestamp>      # on the STAGING server
```

The script refuses to run when `APP_ENV=production`. It verifies the checksums, restores the database
and documents into staging, restarts the stack, prints row counts and the schema revision, and checks
that every document row has its file with the recorded checksum. Finish by signing in to staging, opening
one invoice and its PDF, and downloading one Finance export. Record the date, backup timestamp and result.

## Upgrade

1. Read the release notes for migrations and configuration changes.
2. Deploy the new tag to staging, run the Playwright workflows against staging data that may be changed,
   and complete a restore verification if the release contains a migration.
3. On production: `./scripts/backup.sh`.
4. Set the new `IMAGE_TAG` in `.env.production`.
5. `COMPOSE pull && COMPOSE up -d --wait`. `migrate` runs first; the API and workers start only if it succeeds.
6. Check `COMPOSE ps`, `/api/health/ready`, sign in, open the queue, and check Administration > Background jobs.

Expect under a minute of interruption while containers restart. Background jobs in flight are retried.

## Rollback

- **No migration in the release, or the migration only added tables or nullable columns:** set the previous
  `IMAGE_TAG` and run `COMPOSE up -d --wait`. The older code ignores the additions.
- **The migration changed or removed something the old code needs:** stop the application services
  (`COMPOSE stop web api worker beat`), restore the pre-upgrade backup (database and documents, same steps
  as the restore script but on production, by two people), set the previous `IMAGE_TAG`, start. Work
  entered after the backup is lost, so decide quickly and tell users what to re-enter.
- Migration `0002` (agreement terms, sector manager verification) leaves existing records that were only
  "submitted" waiting for the sector manager: they stop counting for invoices until verified. Tell the
  stations before upgrading. Its downgrade fails by design once the new states are in use.
- `alembic downgrade` exists for the initial migration and must be written and tested for each later
  one; prefer backup restore for anything that deletes data.

## Monitoring

- **Health:** `GET /api/health/live` (process up) and `GET /api/health/ready` (database, Redis, document
  storage). Point the airline's uptime monitor at `/api/health/ready` through Nginx.
- **Logs:** every service writes one JSON object per line to stdout, with a request id that also appears in
  the `X-Request-ID` response header and in audit entries. `COMPOSE logs -f api worker`. Ship them to the
  airline's log platform if it has one; Docker rotates them locally (10 files of 20 MB).
- **Errors:** unhandled API and worker errors go to the Sentry-compatible DSN. Browser errors are posted to
  the API and logged as `client error`.
- **Background jobs:** Administration > Background jobs lists failed jobs with the error, and jobs stuck over
  10 minutes. Retry is safe: matching and export generation are idempotent. A scheduler re-queues stuck
  jobs every 5 minutes, up to 4 attempts.

## Common situations

| Symptom | Check | Action |
| --- | --- | --- |
| Invoice stays "Awaiting matching" | Background jobs: failed or stuck | Fix the cause shown in the error, then Retry. Is the worker healthy? |
| Finance export shows "Failed" | Background jobs | Finance user: "Generate file again". The handoff itself is already recorded. |
| `/api/health/ready` returns 503 | The `checks` object in the response | Restart the named dependency; check disk space for storage. |
| User cannot see a station | Administration > Approval permissions | Assign the station. Out-of-scope records answer "not found" by design. |
| Account locked | 5 wrong passwords lock for 15 minutes | Wait, or an administrator resets the password (clears the lock). |
| Invoice lines show "Not verified by sector manager" | The flight record's status at the station | The sector manager verifies the day; matching re-runs by itself. |
| Invoice lines show "No approved rate" for a real contract | Rate versions: do they cover the flight date? | Enter the notified rates (Contracts > Escalate rates), second administrator approves. |
| Rate cannot be approved | Overlap message | Adjust dates or retire the other rate; the entering administrator cannot approve. |

## Support ownership

To be filled in by the airline before go-live. Names, not teams, with a deputy for each.

| Area | Owner | Deputy | Hours |
| --- | --- | --- | --- |
| Server, Docker, network, TLS renewal | | | |
| Backups and restore verification | | | |
| Application faults and releases | | | |
| User accounts, stations, approval permissions | | | |
| Contracts, rates and tolerances (business data) | | | |
| Finance export format and receipt | | | |
| Security incidents | | | |
