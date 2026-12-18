# Salesway assistant security upgrade — updated 14 December 2026

## Delivery status

This change is assistant hardening, **not completion of the requested enterprise multi-tenant system**. Do not deploy this application as a shared service for unrelated organizations. Tenant ownership, assigned-record authorization, PostgreSQL RLS and worker scope propagation are not present in the current business schema.

## Inspected architecture and findings

FastAPI uses `require_auth` for business routes, a shared bearer token for system access, and revocable cookie sessions for verified users. `auth_users.role` is owner/member. There are no tenant/workspace membership or team tables. Business entities have no tenant foreign keys; `WorkspaceSettings` uses a singleton row. Repository lookups, aggregate queries, exports and workers operate over that single company. Existing member access permits shared business reads. This is not multi-tenant RBAC.

The assistant uses LangChain StructuredTools in a bounded LangGraph loop. Its only tools read data or prepare previews; writes execute through existing services after a separate authenticated confirmation. Conversations are actor-owned. The graph is recreated per request: no persistent LangGraph checkpoint store, vector database, semantic RAG or assistant Redis response cache was found in the inspected assistant paths. The original HTTP endpoint remains whole JSON; the live SSE endpoint added afterwards is described in `assistant-streaming.md`.

The greeting defect had two causes: business tools were always exposed, and the deterministic test planner defaulted unmatched requests to analytics. The local Ollama planner could also choose analytics without a prior intent boundary.

## Threat model

Assets: company contacts and emails, private chat history, integration secrets, outbound email/calendar authority, provider credits and customer trust.

Trust boundaries: browser/session → API; user-controlled chat → classifier; model → tool gateway; untrusted email/website records → model; approval UI → durable operation ledger; queued job → external provider.

Principal threats and current controls:

- Unsolicited reads: conservative validated routing before tools, deterministic greetings and acknowledgments, resource restrictions at tool execution.
- Indirect instruction attempting writes: read questions do not receive proposal tools; all writes still require a human confirmation. Record text remains untrusted. Injection flags are only telemetry, not proof of safety.
- Role/context forgery: frozen context resolved from existing server-side session; no caller-supplied role, workspace or tenant accepted. Unknown roles receive no permissions. Shared API tokens retain system-level authority.
- Approval tampering/replay: HMAC binds actor, legacy workspace, role, conversation, action UUID, payload, preview and expiry. Existing atomic claim prevents repeated execution. Role and session are checked again before execution. Missing legacy approval signatures fail closed.
- Stale history: role-tagged conversations cannot be replayed after a role change; bounded history and configured retention. Expired histories are inaccessible, and purged for that actor when opening a new chat. Explicit owned deletion removes child requests/previews. No global scheduled purge or encryption-at-rest implementation is claimed.
- Model output leakage: complete JSON presentation is checked for configured secrets, unsafe markup, unsupported UUIDs and selected unconfirmed-execution claims before returning. This is a limited validator, not a general factual/PII guarantee. Authorized business email addresses remain visible by design.
- Tool abuse: allowlisted structured inputs, per-call timeout/result-byte bound, existing graph-call and conversation concurrency limits. No SQL, shell, arbitrary URL or filesystem tool exists.

## Implemented changes

`assistant_intent.py`: all requested intent names, deterministic conservative routing, separate injection hint, ambiguous requests ask for detail. Tool availability and execution resource restrictions are independent of model output. Explicit critical analytics requests use deterministic SQL counts and scoped metric labels without asking the model to choose a data source. General knowledge has no workspace tools. Classification is rule-based; unsupported paraphrases may require clarification. Arbitrary conversational follow-up references are not resolved automatically.

`authorization.py`: one central owner/member permission map reused by protected business APIs and the assistant.

`assistant_security.py`: immutable actor/role/permission/request/conversation context; owner read/propose/execute; member shared read only. Authentication is reused. This adds assistant authorization to the existing roles, not a parallel identity system. The central API authentication dependency now also denies member writes, exports, analytics and administrative endpoints. Members retain shared business reads; record assignment isolation is not implemented. Unknown roles fail closed.

`assistant_gateway.py`: explicit tool risk/permission/approval/timeout/result-size policies. `assistant_output.py`: pre-response checks. Per-model inference concurrency, a per-call timeout and a per-process provider circuit breaker are enforced; these are not distributed per-tenant quotas. No external model fallback was added; existing Ollama private endpoint/cloud-tag restrictions remain.

`009_assistant_approval_binding.py`: nullable approval HMAC (old approvals cannot execute), conversation role binding (legacy chats conservatively treated as owner history). Existing business rows are unchanged.

`api/v1/assistant.py`: revalidates session/role around reads and proposals, verifies signed approvals before durable claim and immediately before service execution, actor-owned history deletion and retention. Role changes are visible to later checks; database-level policy races are not solved without scoped transactions/RLS.

Angular: analytics metrics require explicit analytics intent; account role changes clear local conversation state; history deletion has confirm/keep controls. Existing interpolation and limited bold rendering do not execute HTML. Validated-sentence live streaming and disconnect cancellation were added in the subsequent streaming change; see `assistant-streaming.md`.

Logging: intent/version/injection hint, model latency/token usage (when provided), tool counts, output-validation flags, approval decisions, operation IDs, backend status, and denied permission/request IDs; hashed actor identifiers for denies, no prompt bodies. Request IDs are server-generated and private API responses use no-store headers. Session revalidation refreshes session/user rows instead of trusting the session identity map. Validation exceptions no longer log rejected input values. This is not an immutable security event store or alerting service.

## Prioritized remaining implementation

1. **P0 — data model and authorization:** add organizations/workspaces/memberships/teams/assignments and a resource policy service backed by those memberships. Preserve existing users/data in an explicit legacy workspace. Define owner/admin/member roles and field/export permissions. Backfill foreign keys and cross-resource tenant constraints before enforcing them.
2. **P0 — all data paths:** apply the same policy in business APIs, repositories, joins, counts, search, exports and workers. Store originating actor/workspace and scope version on jobs and revalidate before external delivery. Shared API tokens need explicit scoped service identities. A chatbot-only filter cannot provide isolation.
3. **P0 — PostgreSQL:** separate migration owner from runtime role; FORCE RLS on tenant tables; transaction-local `set_config` from verified context after every transaction starts, safe across pooled connections and service commits. Fail closed when unset. Test direct SQL, joins, counts, writes, concurrent tenants and actual non-owner app role. Merely using a NOBYPASSRLS role is not evidence of isolation.
4. **P1 — fine-grained history and approvals:** bind policy versions/resource grants, revoke old approvals/checkpoints on membership changes, scheduled secure retention purge, data encryption and deletion/backup lifecycle. Current role binding does not track future record assignment changes.
5. **P1 — operational security:** protected append-only audit destination and alerts, per-workspace distributed quotas, cross-worker circuit breaker coordination, provider backoff policy, dependency scanning and SBOM, least-privilege containers/networks, verified backup restoration, production TLS/secret management. Review all existing endpoint access, not just assistant endpoints.
6. **P1 — quality/UX:** multilingual structured classification evaluation, broader natural conversation/language evaluations, contextual reference resolution, grounded-answer validation and denied-action UX. Live streaming/cancellation are documented separately. Add RAG ACL enforcement only if semantic retrieval is introduced.

## Configuration and migration

- `ASSISTANT_RETENTION_DAYS=30` (allowed 1–365). Retention is access expiry plus lazy per-user purge, not guaranteed wall-clock erasure.
- Use a strong private `SECRET_KEY`. Rotating it invalidates existing action signatures. Never commit `.env` or OAuth credentials.
- Run Alembic to revision `009_assistant_binding` before starting the updated API. Old pending confirmations intentionally require fresh previews.
- Continue private local Ollama; never expose port 11434 publicly. Existing local Docker binds the API/DB to loopback. Production TLS, IAM and backup verification require deployment-specific work.
- A global system bearer token remains privileged. Do not share it with end users or expose it in Angular.

## Verification record

Final verification on 14 December 2026: **182 backend tests passed on SQLite** (87.57% coverage), and **182 passed on disposable PostgreSQL** using a NOSUPERUSER/NOBYPASSRLS role. **32 Angular tests passed**, the production build passed and Ruff passed. The Angular assistant stylesheet retains its existing 4KB advisory budget warning (7.8KB total, below the hard limit). No RLS policy was created or proven by these regression tests. SQLite and PostgreSQL regression suites use synthetic test data and local providers. They do not prove live customer email delivery, live Google Calendar behavior, RLS isolation, secure streaming, or a penetration test. No RAG test is applicable. Subsequent live SSE tests and remaining streaming limitations are documented in `assistant-streaming.md`.

## Reference guidance

The approach follows backend authorization and least agency rather than trusting model prompts: [OWASP Excessive Agency](https://owasp.github.io/www-project-top-10-for-large-language-model-applications/2_0_vulns/LLM06_ExcessiveAgency.html), [OWASP AI/LLM security testing](https://owasp.github.io/DevSecOpsGuideline/2-Process/2-4-Test/2-4-6-AI-LLM-Application-Security-Testing/). These references are design guidance, not a security certification.

## Change inventory for this security phase

Backend: agents/sales_assistant.py; api/v1/assistant.py; core/config.py, security.py, middleware.py, exceptions.py; services/assistant_intent.py, assistant_security.py, assistant_gateway.py, assistant_output.py, assistant_runtime.py, authorization.py, auth.py, assistant_tools.py; schemas/assistant.py; models/assistant.py; Alembic 009; .env.example.

Frontend: services/assistant.ts and its tests; models/assistant.ts; pages/assistant component, template and tests. Security tests: tests/api/test_assistant_security.py, plus existing assistant regression fixtures now request the actual resource being tested. Prior uncommitted assistant/Ollama work was preserved.

Local runtime verification: the migrated API greeting path returned zero model calls and zero business tools with private no-store responses and server-generated request IDs. The deterministic scoped lead-count check and an actual local Ollama bounded lead search both passed. A temporary synthetic QA owner/session and conversation were used and removed after the read-only checks; no customer email or calendar commitment was authorized by this security test.
