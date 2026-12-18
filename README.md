# Skilledhat Sales Automation

Single-company sales workspace: Angular 21, FastAPI/Python, PostgreSQL,
Celery and Redis. Business discovery, website evidence, app checks, CRM,
reviewed email outreach, inbox replies, follow-ups and calendar scheduling.

## Local development

Use Python 3.13, Node 22.14+ compatible with Angular 21, Docker and Compose.
Copy `backend/.env.example` to `backend/.env` and configure providers privately.
Create `backend/venv`, install `backend/requirements-dev.txt`, and run `npm ci`
inside `frontend`. From the repository root run `bash scripts/local.sh start`,
then open http://localhost:4202/#/login. The owner signs up with the configured
owner/sender email and verifies their email.

`bash scripts/local.sh stop` preserves workspace volumes.
`bash scripts/local.sh backup` creates a private database dump under `.local/backups`.
Live providers require working credentials; Google `invalid_grant` requires reauthorization.

## Tests and delivery

See [CI/CD documentation](docs/ci-cd.md) for checks, test isolation, artifacts,
delivery and rollback. Successful main-branch runs produce a tested delivery
bundle; server deployment remains manual.

Never commit `.env`, OAuth client JSON, mailbox contents, database dumps or API keys.
CI uses local providers and does not send customer email or run paid discovery.

### Internal Sales Assistant

The **Sales Assistant** page uses LangChain tools and LangGraph to read real workspace records and prepare reviewed actions. Responses include styled headings, highlights, source records and expiring confirmation cards. Email approval and sending remain separate confirmations. See [assistant configuration, capabilities and safeguards](docs/sales-assistant.md).

For real on-device AI inference, see [local Ollama setup](docs/local-ollama.md). The standard local lifecycle keeps external delivery disabled; enabling SMTP/calendar delivery is a separate explicit action.

Assistant security implementation, threat model, verification, and remaining enterprise isolation work: [security upgrade notes](docs/assistant-security-upgrade.md).

Live chatbot streaming, Stop/retry behavior, and response-language policy: [streaming notes](docs/assistant-streaming.md).
