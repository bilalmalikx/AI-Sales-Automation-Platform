# Skilledhat Sales Assistant

The **Sales Assistant** page is an authenticated internal workspace chatbot. It uses LangChain `StructuredTool` and `ChatOpenAI` with a bounded LangGraph `StateGraph` loop. Business records come from the existing database; the model cannot execute writes directly.

## Run and configure

Use the existing local lifecycle described in the README (`bash scripts/local.sh start`). Migration `008_sales_assistant` adds private conversations, idempotent message requests and expiring action previews. Existing sales records are preserved.

The assistant reuses backend-only `AI_PROVIDER`, `LLM_BASE_URL`, `OPENAI_API_KEY` (or `GROQ_API_KEY`) and `LLM_MODEL` settings. Optional settings:

- `ASSISTANT_ENABLED=true`: enables the authenticated API.
- `ASSISTANT_MODEL=`: optional model override; otherwise uses the existing LLM model. The model must support OpenAI-compatible tool calling.
- `ASSISTANT_MAX_TOOL_CALLS=6`: maximum executed tool calls per message (1–10).
- `ASSISTANT_MAX_LLM_CALLS=4`: maximum model turns (1–6).
- `ASSISTANT_TIMEOUT_SECONDS=25`: timeout per model turn (5–60).

`AI_PROVIDER=local` is an explicitly labelled deterministic test mode: real database reads, no live model inference and no automatic action proposals. Provider failures return a visible error; they do not fabricate results or silently switch to mock data.

## What it can do

Read workspace reports (all time, today, last seven days), search leads and company evidence, inspect campaigns, email drafts and revisions, incoming replies, follow-ups, meetings and sync errors, discovery runs, prospects, outreach workflows and jobs. Use related lead/campaign filters and inbox intent to narrow results. Results show at most ten matching rows, with totals and internal workspace links. Integrations reports show configuration, not a live connectivity claim.

Prepare reviewed actions for fresh business discovery, campaign creation/status changes, lead/prospect outreach preparation, draft edits, email approval, sending an already approved email, saving a reply draft, scheduling/cancelling follow-ups, and booking/rescheduling/cancelling meetings.

Examples:

- “Aaj kitni leads, sent emails aur replies hain?”
- “Show London leads and their app research evidence.”
- “Prepare a search for 10 restaurants in London, UK. Show the cost before starting.”
- “Show the full email draft, recipient and current revision for this contact.”
- “Prepare a meeting for this contact at the time we agreed: 2026-12-18T15:00:00+05:00, Asia/Karachi.”

Ask for a specific campaign, contact and agreed time when needed. An unknown or missing field requires clarification. App-not-found evidence does not prove app absence or buying intent.

## Confirmation boundary

1. The graph reads records and creates a preview; no business mutation executes.
2. The user reviews the complete preview, checks its acknowledgement and clicks **Confirm action**. Text such as “yes” is not confirmation.
3. The backend atomically claims the preview once, revalidates it and delegates to existing guarded sales/discovery services.
4. The card displays the actual backend result. Queued is not delivered or calendar-synced; inspect the linked page for final status.

Previews expire after 15 minutes. Cancellation does not execute. Email approval and sending require separate previews and confirmations; sending requires an approved current revision. Draft/meeting revision changes invalidate stale actions. Meeting sync may send an external invitation or update. Discovery displays the current per-run provider charge cap and retains existing daily/monthly limits. Reply creation saves a draft; it does not send.

A repeated confirmation cannot execute twice. An uncertain execution must be checked in the linked workspace page before attempting a fresh action. Existing unsubscribe, public-contact, app-evidence, campaign, delivery, daily-cap and scheduling guards remain authoritative.

## Identity, content and limits

Conversations belong to the current authenticated user (or hashed configured API-token identity); all business members retain the existing shared-workspace permissions. Browser chat state is cleared when account identity changes. In authentication-disabled development mode the identity is shared `development`; do not use that mode for a public deployment.

Only two narrowly scoped tools are exposed: `workspace_data` and `propose_action`. There is no raw SQL, shell, arbitrary URL, credentials or file-access tool. Website and inbox text are untrusted data. UI content uses text interpolation and allowlisted internal routes, never model-provided HTML. Bounded source records are displayed separately from model guidance.

The backend stores chat text and returned business evidence in its database. Relevant user messages and bounded workspace facts are sent to the configured AI provider; avoid entering secrets in chat. Configure provider/account retention policies before production use. This feature does not add a separate chat retention/export policy.

Limits: 5 new conversations/minute, 10 message requests/minute per identity, 50 returned conversations, 100 stored turns per conversation, 6,000 characters/message, 3 previews/turn, bounded history and tool context. Message request UUIDs make retries idempotent. Separate user accounts are required for private history.

## Validation

Tests exercise the actual compiled graph with scripted model responses and real migrated databases/services, including read tools, private history, retry keys, model failures, tool budgets, stale revisions, confirmation acknowledgement, cancellation/expiry, local email delivery and calendar/follow-up actions. Angular tests cover rendering, escaped HTML, bold emphasis, safe routes, multiline composition, retries and confirmation status.

Local-provider tests do not establish live SMTP inbox receipt, Apify quota availability or Google token validity. Existing live-provider checks and credentials still apply. A revoked Google refresh token must be regenerated before claiming successful live calendar sync.

### Local verification — 12 December 2026

The configured live AI provider successfully returned a tool-backed workspace report and a campaign preview in an isolated browser workspace. The campaign count stayed zero until the acknowledgement and Confirm click, then exactly one draft campaign was saved. A temporary provider connection failure displayed an error and was safely retried using the original request key. History and action status survived reload. Both Porcelain and Midnight screens were visually inspected. These checks used disposable records, not the main workspace or customer sends.

Final automated regression: **147/147 SQLite tests**, **147/147 PostgreSQL tests**, **25/25 Angular tests**, Ruff and production build passed. Coverage was approximately 87%. The assistant stylesheet triggers the existing 4 kB advisory budget at 7.8 kB, below the unchanged 8 kB hard limit.

The container QA image reused the installed runtime with **all 21 pinned dependencies verified identical** to `backend/requirements.txt`, then copied the final application and migration code. The isolated API/Redis/Celery/PostgreSQL smoke test includes assistant reads, persisted history and idempotent retries alongside reviewed email, reply, follow-up and meeting workflows. Delivery and calendar providers were local; no customer email or invitation was sent by this validation.
