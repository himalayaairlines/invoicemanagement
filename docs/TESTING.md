# Testing

## Backend (pytest, real PostgreSQL)

```
cd backend
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
export TEST_DATABASE_URL=postgresql+psycopg://afin:afin@localhost:5432/afin_test   # an empty database
pytest -q
```

The suite drops and recreates the schema in the test database through Alembic, so it also proves the
migration applies. Background jobs run inline in tests. Coverage by file:

- `test_security.py`: production configuration rejection, sign-in required, CSRF header, password lockout,
  role permissions, station scope on list, detail, export and download, upload validation, health.
- `test_flight_logs.py`: sector manager verification (staff cannot verify, "not used" needs a reason,
  verified records are locked), a station sees only its contracted services, aircraft-type limits,
  row-level validation with nothing saved, local-to-UTC conversion, optimistic
  locking, submit and return rules, import preview, all-or-nothing commit, idempotent retry.
- `test_00_setup.py`: first administrator from the setup code: off without a code, wrong code refused,
  works once only, audited; the empty system's setup checklist.
- `test_home.py`: each role's work list; loading the QAS agreement from the screen (drafts, unclear
  amounts, second administrator).
- `test_qas_agreement.py`: the Doha QAS amendment loads as drafts with the document's values, dates and
  charging rules, and the four unclear amounts are flagged.
- `test_workflow.py`: minimum quantity, part-unit rounding, quotation items, services confirmed not used,
  payment due dates, yearly escalation with second-administrator approval, every exception kind, tolerance, re-matching idempotence, the full path from station
  entry to the Finance export file, approval limits, handoff once only, database constraints, append-only
  history, rate approval by a second administrator, failed job visibility and retry, queue filters.

## Migrations

```
alembic upgrade head && alembic check && alembic downgrade base && alembic upgrade head
```

`alembic check` fails if the models and the migrations disagree.

## Playwright workflows

They run against a running stack with synthetic data and demo sign-in (never production).

```
docker compose -f docker-compose.demo.yml up -d --build --wait
cd frontend && npm ci && npx playwright install chromium
E2E_BASE_URL=http://localhost:8096 npx playwright test
```

- `01-station.spec.ts`: keyboard entry, failed validation keeps the typed values, save, send to the sector
  manager; the sector manager corrects a quantity, marks a service not used with a reason and verifies;
  status filters, returned record with its reason, Excel import preview with row errors.
- `03-end-to-end.spec.ts`: no invoice or Finance links; station logs a flight and sends it, the sector
  manager returns it with a reason, the station corrects and re-sends, the manager verifies and the
  record is locked.
- `05-home.spec.ts`: the station's step in the two-step process, work list, the sector manager going from
  Home straight to the day to verify, the administrator's checklist and agreement loader.
- `04-admin.spec.ts`: the QAS turn rates by date, charging rules, the four flagged drafts, contract terms,
  the service catalogue, rate effective dates and approval status, search, second-administrator rule, audit
  history, background jobs.

The specs create their own flights and invoices with unique numbers, so they can be re-run on the same stack.

## CI

`.github/workflows/ci.yml` runs on every push and pull request: frontend type-check and build; backend
migrations and tests on a PostgreSQL service; then the Docker stack is built and the Playwright workflows
run against it through Nginx with a real worker and Redis.
