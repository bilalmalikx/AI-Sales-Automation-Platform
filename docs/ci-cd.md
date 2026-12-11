# CI/CD and delivery

## Triggers and stages

`.github/workflows/ci.yml` runs on pushes to `main`, pull requests targeting
`main`, and manual dispatch. It uses read-only repository permissions, cancels
superseded branch runs and needs no live provider secrets.

1. **Frontend:** Node 22.14.0, locked `npm ci`, Angular tests and production build.
   `frontend-production` contains `dist/frontend/browser`.
2. **Backend:** Python 3.13, pinned development requirements, Ruff lint/format,
   pytest on SQLite and isolated PostgreSQL 16. Fixtures apply Alembic migrations.
   Coverage must reach 70%. JUnit/XML/HTML coverage reports upload even on failure.
3. **Docker workflow:** after both checks pass, build the backend and start
   PostgreSQL/Redis/API/worker/scheduler with local providers. The smoke test covers
   campaign activation, durable AI workflow, review/approval, local MIME delivery,
   signed test reply, follow-up cancellation, meeting create/reschedule/cancel,
   analytics and unsubscribe. Logs and cleanup run even on failure.
4. **Delivery:** only successful main-branch push/manual runs package the compiled
   frontend, tracked backend source, scripts, docs and exact Git SHA. Download
   `skilledhat-delivery-<SHA>` for the tarball and `SHA256SUMS`.

Artifacts expire after seven days, subject to repository policy. Retain needed
versions separately. Pull requests validate but do not produce delivery bundles.
This is continuous delivery packaging; automated server deployment, hosting and
container-registry publishing are not enabled.

Celery 5.4.0, Kombu 5.6.2 and redis-py 5.3.1 are pinned together. Fresh installs
must retain this compatible transport set: newer unpinned Kombu releases can
require a newer Redis client even when Celery itself still installs. The Docker
check waits for a real worker ping before submitting jobs.

## Reproduce locally

From `backend`, with its virtual environment active:

```bash
python -m pip install -r requirements-dev.txt
ruff check app tests
ruff format --check app tests
python -m pytest
```

SQLite uses a temporary database. To test PostgreSQL, set
`SALESWAY_TEST_DATABASE_URL` to a dedicated disposable asyncpg database URL.
Never use the real workspace database: fixtures clear all tables.

From `frontend`:

```bash
npm ci --no-audit
npm test
npm run build:production
```

From the repository root, with Python `httpx==0.28.1` installed:

```bash
bash scripts/ci-smoke.sh start
python backend/scripts/smoke.py --url http://localhost:8003
bash scripts/ci-smoke.sh logs
bash scripts/ci-smoke.sh stop
```

CI defaults to project `salesway-ci`, API 8003 and database 15433. Free these
ports before running it. Cleanup deletes the named CI project's volumes only;
the script refuses project names outside the `salesway-ci` prefix. Never load
live Compose overrides into this stack. Auth is disabled in this disposable
workflow test; separate backend tests verify signup, verification replay/expiry,
verified-only login, invitations, lockout, CSRF, hashed tokens and logout.

## GitHub operation

Open **Actions → CI and delivery**, inspect every required job for the intended
commit, then download the delivery artifact. A maintainer must enable Actions
if disabled and optionally configure branch protection requiring the frontend,
both backend matrix jobs and Docker workflow check. These settings are not
changed by committing a workflow.

On Linux, verify `sha256sum -c SHA256SUMS`; on macOS compare `shasum -a 256`
against the supplied checksum. Extract the bundle and inspect `REVISION`.

## Manual promotion and rollback

The bundle has backend source, not a prebuilt image. Build its Dockerfile on the
target Linux host. Keep private environment files outside the bundle. Production
Angular expects `/api/v1` on the same origin; configure a reverse proxy accordingly.
Configure HTTPS, auth/frontend origin, CORS, database, Redis, a strong secret key
and live providers explicitly. Development Compose defaults are not production
configuration.

Before migrations, take and verify a database backup. Apply Alembic migrations,
start services, check `/health/ready`, verified login and provider connections.
Review outreach drafts before sending. Preserve the previous known-good
bundle/image and SHA. Roll back application code only after checking schema
compatibility. Do not blindly downgrade migrations or overwrite new business
data with an old backup; stop writes and review a restore plan if necessary.

## Limits

CI tests local providers: it does not prove live email receipt, real customer
replies, Google booking, paid discovery results or load capacity. Expired/revoked
Google OAuth tokens need reauthorization. Password recovery, multi-tenant billing,
hosting, production monitoring and automatic server deployment are not part of
this workflow.
