# Live assistant streaming

The Angular chatbot sends authenticated POST requests to `/api/v1/assistant/conversations/{id}/messages/stream`. It uses fetch with the existing HttpOnly session cookie and server-sent events; no token is added to a URL. The previous JSON endpoint remains compatible.

Events: `status` (thinking, permitted reads, preview preparation), `presentation` (validated title/summary snapshot), `reset` (discard a rejected draft), `done` (committed complete reply) and `error` (safe failure). Heartbeat comments keep idle connections alive. `Cache-Control: no-store` and `X-Accel-Buffering: no` prevent caching/proxy buffering. Deployment proxies must allow long-lived responses and forward disconnects.

Ollama/LangChain generation uses actual `astream` responses. Only answer text is displayed; JSON planning, tool arguments and reasoning are not streamed. Complete sentence boundaries are validated against authorized evidence, configured secrets and output rules before release. Incomplete sentences and possible split credentials are held back. Full headings, highlights, evidence and approval cards arrive with the validated, persisted final reply. There is no simulated typing delay. Short deterministic greetings and SQL metrics can complete immediately.

Each text snapshot rechecks the existing session and role. Stopping the browser fetch closes the model stream, rolls back incomplete previews, marks an unfinished request failed and releases its conversation lease. Retry keeps the original idempotency key. A `done` event is sent only after persistence; an interrupted stream never claims a successful operation. Partially displayed text is provisional, not an approval or action result. SSE is not permission to execute a tool.

English is the default response language. The current user message supplies the language hint, independently of historical messages and English tool results. Deterministic greetings/help/clarifications support English, Roman Urdu, Urdu and Hindi. Model instructions also follow the user's current language. The application controls/status labels and stable workspace source labels remain English. Automatic language hints are heuristic, not a universal language detector; explicitly asking for English is supported.

Tests cover arbitrary UTF-8/SSE frame boundaries, actual model chunk extraction, no leaked planning payloads, secret blocking, missing conversation ownership, language hints, Stop/lease cleanup, stable retry, safe HTML rendering and final history replacement. Existing single-company authorization limitations are unchanged; see `assistant-security-upgrade.md`.

## Local verification — 14 December 2026

The real local Ollama SSE check emitted its first presentation snapshot at 0.77 seconds and completed at 5.59 seconds in one measured request. Timing varies with hardware, model loading and prompt length. Streaming replay reused the durable request; actual HTTP disconnect released the lease. Browser QA verified an English greeting, formatted English answers, Stop, and retry. All temporary QA history, users and sessions were removed after verification. The local runner uses a flat constrained schema; conversation-only turns restrict its step to answer, preventing it from selecting unavailable actions.
