# Station service verification

Station staff log their daily flights and the services each flight received. The **sector manager**
confirms which services were actually used and which were not. That verified record is the output of
this system. Vendor invoices, their approval and payment are handled in the airline's other systems;
the invoice-checking and Finance screens were removed on the airline's request (30 November 2026).
Their database tables are kept, unused, so no earlier data is lost.

Each station sees only the services in its own contracts. The Doha ground-handling contract is loaded
from the signed Qatar Aviation Services amendment (see [docs/AGREEMENT-QAS-DOH.md](docs/AGREEMENT-QAS-DOH.md));
everything else is synthetic.

**Status: not production-ready.** The software has passed the technical checks listed in
[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) in a development environment. It has not been run on airline
infrastructure. Apart from the Doha QAS agreement, it holds only synthetic rates, tolerances, vendors and
approval limits, and four amounts of that agreement could not be read from the scan. It may be
called production-ready only after the remaining technical verification and airline user acceptance in
that document are signed off.

## What is in the repository

| Path | Contents |
| --- | --- |
| `backend/` | FastAPI API, SQLAlchemy models, Alembic migrations, Celery worker, tests |
| `frontend/` | React + TypeScript application, Nginx config for the image, Playwright workflows |
| `docker-compose.yml` | The real system on one PC or local server: starts empty, first-run setup, HTTP on port 8095 |
| `docker-compose.demo.yml` | Demo with invented sample data and one-click sign-in, port 8096; also used by CI |
| `docker-compose.prod.yml` | Production stack (HTTPS, private database and Redis, persistent volumes, health checks) |
| `deploy/nginx/prod.conf` | Production Nginx configuration |
| `scripts/` | Backup and staging restore verification |
| `.github/workflows/ci.yml` | Frontend build, backend tests on PostgreSQL, migrations, Playwright on the Docker stack |
| `docs/` | Deployment, operations, testing, acceptance |

## Run it on a Windows PC

Requires Docker Desktop, running.

| To | Do | Address |
| --- | --- | --- |
| Start the **real** system | double-click `start.cmd` | http://localhost:8095 |
| Stop it (data is kept) | `stop.cmd` | |
| Back it up | `backup.cmd` (writes to `backups\`; copy that folder elsewhere) | |
| Try the **demo** with sample data | `start-demo.cmd` / `stop-demo.cmd` | http://localhost:8096 |

**The real system starts empty.** On first start, `start.cmd` creates `.env` (random secret key and database
password) and `setup-code.txt`. Open the page, enter the setup code, and create the first administrator.
The Home page then shows a setup checklist: stations, a second administrator, contracts (the Qatar
Aviation Services Doha agreement loads with one button), rate approval, accepted differences, and people.
Keep `.env` private and delete `setup-code.txt` once the administrator exists.

**Trying it with invented data inside the real system:** Administration → Background jobs and demo data →
**Load demo data** (only while the system has no stations or vendors of its own). Demo people (not demo
administrators) can then sign in from the sign-in page. **Remove demo data** deletes every demo record with
its documents and history in one step and keeps the real administrators and any real data.

**The demo** is a separate set of containers and data with invented flights, invoices and people, and a
one-click sign-in as any of them. Nothing done in the demo touches the real system.

For a server with HTTPS for many users, use `docker-compose.prod.yml` (docs/DEPLOYMENT.md).

## Screens

- **Home**: for every person, what needs their attention now (flights to send, records to verify or
  correct), with one button per task; the two steps with their own step marked; and for administrators,
  the setup checklist.
- **Flight log** (station): flights for a period (from–to date, with Today / Last 7 days / This month)
  and a flight-number search. Each row is one segment with its departure and arrival dates, Departure
  from and Arrival in (one of them is the station, which makes it an arrival or a departure), the
  registration chosen from the airline's aircraft (the type follows), passengers, POB by nationality,
  cargo in and cargo out (kg) and the amount as per contract. Scheduled and actual times are logged only
  at stations set to log them (not at KTM). **Add return flight** enters the outbound and return legs at
  once. Tick several flights to add one service to all of them, with the total shown.
- **Service sheet** per flight: Type of flt (Schedule, Charter, VIP), air turn back, one-leg load and MTOW;
  the services picked from the station's contract list (main charge first, then cargo, then the services
  most used) with quantity and an amount filled in from the rate, which can be changed; the total with tax.
  Cargo in + out goes onto the general cargo line by itself.
- **Verify by**: the station selects flights and types the name of the person who verified them. A saved
  or verified flight can still be corrected: the reason must be given, the change is kept in the audit
  history (administrators see it), and a verified flight goes back to not verified. A sector manager can
  return a flight with a reason.
- **Rates and costs** (contract team; sector managers can view):
  - *Rate sheet*: per station and contract, the rate in force for each service, and the adjustments to the
    handling charge (NAC: turnaround USD 2,200; Nepali-registered international -10% always, charter +30%,
    VVIP +100%, one-leg load -15%, GBIA/PKR promotion -50% when switched on, added together on the base;
    an air turn back adds 50% or 100% of that). The contract team changes an adjustment with a reason. A rate is per unit (with an
    optional minimum quantity, "or part thereof" rounding, MTOW band or "on quotation") or a percentage of
    other charges on the flight (e.g. peak hour +25% of basic handling, slack hour -5%). Tax such as VAT 13%
    is set per contract. A new or corrected rate is a draft until a second person approves it.
  - *Flight costs*: the actual cost of each flight as per contract, from the services the sector manager
    verified and the approved rates in force that day; totals per currency; Excel export with every line.
    The same breakdown is shown in each flight's service sheet. Services that cannot be priced (no approved
    rate, MTOW missing for a weight-banded rate, on quotation) are listed and left out of the total.
- **Administration**: stations, vendors, service catalogue, contracts, rate versions (these decide which
  services each station can record), users (station staff, sector manager, administrator), audit history,
  background jobs and demo data. The administrator can also do everything station staff and sector
  managers can, at every station.

## Rules the system enforces

- Station users see and change only their assigned stations: lists, details, exports and downloads.
- A saved flight changes only with a reason, kept in the audit history; a verified flight that changes
  must be verified again. Verification records the name of the person who verified.
- A service can be recorded only if it is in the station's contracts on that date.
- A rate is entered by one administrator and approved by another. Approved rates for the same contract
  and service cannot overlap in time.
- Workflow history and the audit log cannot be changed or deleted (database triggers).

See [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) for what was tested and what still needs the airline.
