# Deployment

Target: one Linux server (or VM) per environment running Docker Engine with the Compose plugin.
Staging and production use the same files with different `.env.production` values
(`APP_ENV=staging` or `APP_ENV=production`).

## 1. What the airline provides

| Item | Notes |
| --- | --- |
| Server | 4 vCPU, 8 GB RAM, 100 GB disk is a reasonable start. Size the disk for documents and backups. |
| DNS name | For example `stationfinance.<airline-domain>`. |
| TLS certificate | `fullchain.pem` and `privkey.pem` from the airline's CA or an ACME client. |
| Container registry | To hold the two built images. |
| Error monitoring | A Sentry-compatible DSN (Sentry or GlitchTip, self-hosted is fine). Required in production. |
| Off-site backup target | Where the nightly backup directory is copied. |
| Firewall | Inbound 80 and 443 only. No inbound access to 5432 or 6379. |

## 2. Build and publish images

From a clean checkout of the release tag:

```
export IMAGE_REGISTRY=registry.example.internal/finance IMAGE_TAG=1.0.0
docker build -t $IMAGE_REGISTRY/afin-backend:$IMAGE_TAG backend
docker build -t $IMAGE_REGISTRY/afin-web:$IMAGE_TAG frontend
docker push $IMAGE_REGISTRY/afin-backend:$IMAGE_TAG
docker push $IMAGE_REGISTRY/afin-web:$IMAGE_TAG
```

Tags are immutable: never rebuild a tag that has been deployed. Rollback depends on it.

## 3. Prepare the server

```
sudo mkdir -p /srv/afin/{app,backups,certs}
# copy docker-compose.prod.yml, deploy/, scripts/ and .env.production.example into /srv/afin/app
# copy fullchain.pem and privkey.pem into /srv/afin/certs (chmod 600 privkey.pem)
cd /srv/afin/app
cp .env.production.example .env.production && chmod 600 .env.production
```

Edit `.env.production` and replace every `REPLACE_ME`. Generate secrets with `openssl rand -base64 48`.
The same database password appears in `POSTGRES_PASSWORD` and `DATABASE_URL`; the same Redis password in
`REDIS_PASSWORD` and `REDIS_URL`. `.env.production` is never committed; `.gitignore` excludes it.

Check the configuration before starting anything:

```
docker compose -f docker-compose.prod.yml --env-file .env.production run --rm --no-deps api python -m app.cli check-config
```

The API refuses to start if, in production: demo sign-in is on, the secret key is short or a placeholder,
cookies are not HTTPS-only, tasks are set to run inline, the development database password is used, CORS
is a wildcard, or no error-monitoring DSN is set.

## 4. Start

```
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --wait
```

Order: database and Redis become healthy, `migrate` applies Alembic migrations and exits, then the API,
worker, scheduler and Nginx start. If a migration fails, nothing else starts.

Verify:

```
docker compose -f docker-compose.prod.yml --env-file .env.production ps        # all healthy
curl -fsS https://<dns-name>/api/health/ready                                 # database, redis, storage: ok
curl -sI http://<dns-name>/ | head -1                                          # 301 to https
```

From another machine, confirm ports 5432 and 6379 are closed.

## 5. Create the first administrator

There is no default account and demo sign-in does not exist in production. Either open the site while
`SETUP_CODE` is set and create the administrator on the setup page, or use the command line:

```
docker compose -f docker-compose.prod.yml --env-file .env.production exec api \
  python -m app.cli create-admin --username Admin100 --name "System Administrator" --temporary
```

People sign in with a username, an email, or either. A password that does not meet the rule (12+
characters, a capital letter and a digit) is accepted only as a temporary one (8+ characters): the
person must choose their own before they can do anything else. The creation is written to the audit log.
Remove `SETUP_CODE` once the administrator exists. Then, signed in as that administrator:

1. Add a second administrator (rates need two: one enters, the other approves).
2. Add stations. Load each ground-handling agreement: for Doha,
   `python -m app.agreements.qas_doh --entered-by <first admin email>` enters the QAS amendment as draft
   rates; for others use Administration (Service catalogue, Contracts, Rate versions). The second
   administrator checks the drafts against the signed copy and approves them (Contracts > Approve drafts).
   See AGREEMENT-QAS-DOH.md for the amounts that must be confirmed first.
3. Set tolerances per currency.
4. Add users, assign stations (each station needs at least one sector manager, who verifies the services
   used), and set approval limits and Finance handoff permission per currency.

Never run `python -m app.seed` outside development and test. It refuses to run when `APP_ENV=production`.

## 6. Document storage

Default: the `documents` Docker volume, mounted only into the API and worker containers. Nginx has no
access to it; every download goes through the API, which checks the user's station scope and writes an
audit entry.

Alternative: S3-compatible object storage (`STORAGE_BACKEND=s3`). The bucket must block all public access
and have versioning on. This backend is implemented but has not been exercised against a real bucket;
test it on staging before choosing it.

## 7. Services and ports

| Service | Purpose | Published |
| --- | --- | --- |
| web (Nginx) | TLS, static files, proxy to API, login rate limit | 80, 443 |
| api (FastAPI) | Application API | no |
| worker (Celery) | Invoice matching, Finance export files | no |
| beat (Celery) | Re-queues jobs stuck for over 10 minutes | no |
| db (PostgreSQL 16) | Data | no (internal network) |
| redis | Job queue | no (internal network, password) |
