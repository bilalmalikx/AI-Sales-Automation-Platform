# Local end-to-end retest — 13 December 2026

The main workspace stayed running on ports 4202/8002. Tests used a separate PostgreSQL/Redis/API/worker stack on 15433/8003 and an Angular QA frontend on 127.0.0.1:4203. Using a separate loopback hostname also kept QA login cookies separate from localhost user sessions.

## Results

- Full backend regression: 147 passed on SQLite and 147 passed on PostgreSQL, approximately 87% coverage.
- Angular regression: 27 passed, including the new logout success/failure tests.
- Authenticated HTTP/worker flow: eight stages passed across real migrated records, cookies and asynchronous workers.
- Configured live AI: LangChain/LangGraph read the three QA leads and returned a tool-backed response; no mutations were allowed.
- Browser: verified-account login, lead form validation and saving, lead list, follow-up date picker/reschedule/cancel, chatbot source records, chat/session restoration after reload, visible logout and protected-route rejection after logout.

The authenticated flow created an account, generated a branded HTML/plain-text verification email, rejected login before verification, consumed a one-use verification token, rejected a wrong password and logged in with a revocable cookie. It created a lead and campaign, generated an outreach draft, rejected an unapproved send, approved it and delivered it through the local worker provider. A due follow-up generated exactly one review draft even when the scheduler ran twice; sending still required approval. A signed incoming reply appeared in the inbox, repeated events were deduplicated and a pending follow-up was cancelled. Meeting creation/rescheduling/cancellation synced through the local calendar worker. Opt-out and revoked-session guards were exercised.

## Fix found during browser testing

The backend and Auth service supported logout, but there was no visible button. Settings now shows the authenticated account and a **Log out** control with busy/error/retry handling. Browser testing confirmed it returns to login and the protected assistant route cannot be reopened after logout.

## Limits of this result

SMTP customer delivery, fresh paid Apify discovery, live IMAP polling and external Google invitations were not executed in this retest. Email and calendar worker delivery used local test providers; incoming replies used the signed webhook. Provider protocol integrations and discovery logic are covered by automated fixtures. The separate live AI check used the configured model with read-only tools. This is not a claim that every live external credential or quota is valid.

## Reproduce

Use a disposable test database only. The PostgreSQL pytest fixture clears all tables in the URL supplied through `SALESWAY_TEST_DATABASE_URL`; never point it at the main workspace (15432).

1. Start only the `salesway-e2e` database and Redis with `SALESWAY_DB_PORT=15433` and `SALESWAY_API_PORT=8003`.
2. Run the full backend suite using the isolated PostgreSQL URL on 15433 (or default temporary SQLite for the SQLite suite).
3. Start the test API/workers with the base compose file and `backend/docker-compose.e2e.yml`, project `salesway-e2e` and the same port variables. Build the current image first when code has changed. This override keeps authentication enabled and every delivery/AI provider local.
4. From `backend`, run `venv/bin/python scripts/authenticated_smoke.py`. The script refuses mismatched provider/auth settings before modifying anything. It assumes the QA owner has not already signed up in this disposable database; start from the test fixture state for a fresh run.
5. From `frontend`, run the Angular CLI with `serve --configuration e2e --host 127.0.0.1 --port 4203` for browser QA. This configuration points only to 127.0.0.1:8003.
6. Stop only the `salesway-e2e` stack and the owned QA frontend when finished. Preserve the main stack.

Generated local evidence is in `.local/qa/` (ignored by git): `authenticated-e2e.json`, `chat.png`, `followup.png`, and `account.png`. Do not commit mailbox messages, credentials or verification links.
