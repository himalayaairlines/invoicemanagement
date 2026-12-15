# Implementation, verification and acceptance status

> **Scope change, 30 November 2026.** The airline uses this system only for flight records and the
> sector manager's verification of the services used. Invoice verification, approval and the Finance
> handoff were removed (screens, API and roles HQ reviewer, approver and Finance). Rows below about those
> functions no longer apply. Their tables stay in the database, unused.

Date of this report: 2026-11-30. Version 1.2.0: real system separated from the demo, first-run setup,
Home page and simpler screens. (1.1.0 added the sector manager step and the Doha QAS agreement.)

**The system is not production-ready.** It becomes production-ready only when every item in section 5 is
signed. Until the airline supplies approved tariffs, tax rules, tolerances, exchange-rate sources and
approval authority, all such values in the system are synthetic and are labelled so on screen.

## 1. Implemented

| Area | What exists |
| --- | --- |
| Real and demo kept apart | The real system starts empty with no demo users or sign-in; first administrator created with a one-time setup code; random secrets per install; the demo runs as separate containers and data on its own port |
| Demo data in the real system | Load invented data to test, try every role except administrator, then remove it exactly in one confirmed step (records, documents and their history); refused if real records depend on demo ones; the history tables stay append-only for everything else |
| Accounts controlled by the administrator | Sign-in by username or email; the administrator creates every account with a temporary password, assigns role, stations and approval limits, resets forgotten passwords and deactivates leavers; temporary passwords must be replaced before anything else; everyone can change their own password |
| Ease of use | Home page per person with what needs attention and one button per task; the five process steps with the person's own step marked; administrator setup checklist; plain status words; every invoice problem explained, with the usual decision marked as recommended; agreements loadable from the screen |
| Sector manager verification | Sector manager role per station; staff send records, the manager corrects quantities, marks services not used with a reason, and verifies; only verified records count for invoices; verified records are locked until returned |
| Agreement terms | Services per station from its contracts with agreement section numbers; dated rates; minimum chargeable quantity; part-unit rounding; on-quotation items; aircraft-type limits; payment terms and due dates; yearly escalation as drafts for second-administrator approval; the Doha QAS amendment transcribed (69 services, 72 rate lines) |
| Station daily flight log | Station, local operating date and time zone header; keyboard grid; local times with UTC; draft, submitted, returned states; all-or-nothing save with row-level errors that keep typed values; Excel import with preview, row errors and idempotent commit; Excel export; HQ return with reason |
| Vendor invoice intake | Invoices come from the airline's invoicing system; HQ adds header, lines and PDF in the queue; control total check. Stations do not handle invoices; HQ returns a doubtful flight record to the station instead |
| HQ verification | Work queue with station, vendor, billing period, status, discrepancy, assignment, age and number filters, held in the URL; scroll position restored; CSV export; review workspace with lines, matching flight record, approved-rate calculation, exceptions, in-place PDF preview, history; resolve, reopen, return, verify |
| Approval and Finance | Totals per original currency with no cross-currency addition; unresolved exceptions, overrides and approval history per invoice; approve or send back within per-currency limits; Finance handoff once per invoice into a CSV export; actions shown only when role, permission and workflow state allow |
| Administration | Searchable stations, vendors, contracts, rate versions (effective dates, approval status, second-administrator approval), tolerances, users with station assignment and approval permissions, audit history, background jobs with retry |
| States and access | Loading, empty, error and permission-denied states; labelled controls; visible focus; status always written as text; larger touch targets on tablets |
| API and data | FastAPI; PostgreSQL schema with check, unique, foreign-key and exclusion constraints; Alembic migration; one transaction per request with row locks on state changes; optimistic version checks; append-only audit log and workflow history |
| Background work | Celery worker and scheduler on Redis; job table written in the same transaction as the business change; idempotent handlers; retries; stuck-job sweeper; failed-job view |
| Security | Station scope on list, detail, export and download; HTTP-only session cookie with CSRF header check; password hashing (scrypt); lockout after 5 failures; upload type and size validation; private document storage behind an authorised endpoint; startup configuration validation; demo sign-in impossible in production; no credentials in the repository |
| Delivery | Dockerfiles; local Compose stack; separate production Compose with HTTPS, internal-only database and Redis, persistent volumes and health checks; Nginx configs; CI workflow; backup and restore-verification scripts; documentation |

## 2. Tested, and where

All of the following was run on 2026-11-30 in a Linux development environment, not on airline infrastructure.

| Check | Result | Environment |
| --- | --- | --- |
| Backend test suite, 35 tests | Pass | PostgreSQL 16.15, Python 3.13 |
| Migrations 0001 to 0004: upgrade, model drift check, downgrade, upgrade; 0002 also applied to a database holding data | Pass | PostgreSQL 16.15 |
| Frontend type-check and production build | Pass | Node 22 |
| Playwright, 13 tests including Home, sector manager verification and station entry through Finance export download | Pass, twice in a row on a freshly seeded demo database |
| First run of the real system: setup code, first administrator, checklist, loading the QAS agreement from the screen | Pass | Browser against an empty database |
| Docker images build and the stack starts on the airline PC (Windows, Docker Desktop) | Pass | Done 2026-11-30 | Chrome 153 against the built frontend, the API, a real Celery worker and scheduler, Redis and PostgreSQL |
| Production configuration validation rejects unsafe settings; seed refuses production | Pass | Command line |
| Both Compose files parse; production file publishes only ports 80 and 443 | Pass | `docker compose config` |

## 3. Not yet verified

These were written but could not be executed in the environment used, because it has no Docker daemon,
no Nginx and no outside services. Each needs one successful run before staging acceptance.

| Item | How to verify |
| --- | --- |
| Nginx configurations (dev and production), including the login rate limit and CSP with the PDF preview | Start the stack; open a PDF preview through Nginx; `nginx -t` |
| The Playwright workflows through Nginx on the Docker stack | CI `e2e` job, or the commands in TESTING.md |
| The CI workflow itself | First push to the repository host |
| HTTPS with the airline certificate, HSTS, redirect | Staging deployment |
| Backup script and restore-verification script | Run both on staging |
| S3-compatible document storage | Staging with a real bucket |
| Error delivery to the monitoring DSN | Trigger a test error on staging |
| Load: realistic invoice sizes (hundreds of lines) and concurrent reviewers | Staging with representative data |
| Tablet use at a station | Hands-on with the stations' actual devices |
| Accessibility audit with assistive technology | Manual review; only labels, focus and text status were built in and spot-checked |

## 4. Design assumptions that need confirming

The request covered screens and delivery. The data model and workflow rules below were designed to fit
them and are assumptions until the business confirms them.

0. The sector manager verifies the services recorded per flight, and that verified record is what vendor invoices are checked against. A sector manager may also enter a record and verify it themselves. If the airline wants the manager to confirm each vendor invoice line directly instead, or wants entry and verification by different people, that is a change.
1. One flight-log record per movement (arrival or departure), keyed by station, local date, flight number and movement.
2. A service's vendor is taken from the single contract covering that service at that station on that date. If two vendors are contracted for the same service at one station, entry is refused until HQ resolves it.
3. Expected amount is approved unit rate times chargeable quantity (verified quantity, with the agreement's minimum and part-unit rounding). Bands (distance, page counts) and wide/narrow body are separate services. No night or delay surcharges, and no percentage surcharges.
4. No tax is modelled. Lines carry one amount in the invoice currency.
5. Tolerance is an absolute amount per line per currency.
6. A line within tolerance is paid as billed.
7. Roles: station agent, sector manager, HQ reviewer, approver, Finance, administrator. The administrator can do everything every other role can, at every station, with no approval limit. Two controls still apply to everyone, the administrator included: the approver must differ from the verifier, and a rate must be approved by a different administrator than the one who entered it. Approval limits are per user per currency against the approved invoice total.
8. Invoices are not submitted by stations here: HQ enters them from the invoicing system. A direct feed from that system is not built yet. A vendor's corrected invoice is entered under its new invoice number.
9. The Finance export is a CSV with one row per invoice. It is not yet in any accounting system's import format.
10. Sign-in is by email and password managed by administrators. There is no single sign-on, no self-service password change, and sign-out does not revoke a session token before it expires (deactivating a user takes effect at once).

## 5. Gate to production-ready

### Depends on airline infrastructure

- [ ] Staging and production servers, DNS names, firewall rules (database and Redis unreachable from outside the host)
- [ ] TLS certificates and a renewal owner
- [ ] Container registry and who may push release tags
- [ ] Error-monitoring DSN and log shipping destination
- [ ] Off-site backup target, retention period, recovery time and recovery point objectives
- [ ] Decision on document storage (server volume or object storage) and malware scanning of uploads
- [ ] Identity: confirm local accounts, or integrate the airline's directory or single sign-on
- [ ] Outbound email or messaging, if stations should be notified of returned records (not built)
- [ ] Finance or ERP interface: file format, delivery method, and acknowledgement of receipt

### Requires business sign-off

- [ ] The Doha QAS agreement as transcribed in AGREEMENT-QAS-DOH.md, checked row by row against the signed copy, including the four amounts unclear in the scan
- [ ] QAS rates from 1 April 2025 (CPI-adjusted): not in the amendment, so none are loaded
- [ ] Annex B 2.0 paragraph 1.1 (what the turn rate includes) and the other open points listed in AGREEMENT-QAS-DOH.md
- [ ] Agreements for the other stations (everything outside Doha is synthetic)
- [ ] Approved tariffs and contracts per station and vendor, with effective dates (replace all synthetic rates)
- [ ] Tax rules per jurisdiction, and whether invoices are checked net or gross
- [ ] Tolerances per currency, and whether they are absolute, percentage or both
- [ ] Exchange-rate source and conversion basis, if any consolidated total is ever to be shown
- [ ] Approval authority matrix: who approves what, to which limit, in which currency; who may hand off to Finance
- [ ] Who may enter and who may approve rates
- [ ] The assumptions in section 4, in particular rate structure (item 3) and invoice correction (item 8)
- [ ] Audit and document retention periods
- [ ] Support ownership table in OPERATIONS.md

### Technical verification

- [ ] Every item in section 3 run successfully on staging
- [ ] CI green on the release tag
- [ ] Backup taken on staging and restore verification passed
- [ ] Upgrade and rollback rehearsed once on staging
- [ ] Security review by the airline (configuration, access, dependency scan)
- [ ] Synthetic data absent from production; first administrator provisioned by command line

### User acceptance

- [ ] Station agents from at least two stations complete a real day's log, including an Excel import, on their own devices
- [ ] HQ reviewers verify real invoices from at least two vendors and two currencies against approved rates
- [ ] An approver and a Finance officer complete approval and handoff, and Finance confirms the export loads into their process
- [ ] Each group signs off, with open issues listed and accepted or fixed

Sign-off: technical lead ____________  Finance process owner ____________  Station operations ____________  Date ________
