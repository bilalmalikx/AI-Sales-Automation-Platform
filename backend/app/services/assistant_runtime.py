"""Per-process inference bounds and circuit breaker. Never switches providers."""

import asyncio
import time
import weakref
from dataclasses import dataclass

from app.core.config import settings
from app.core.exceptions import ExternalServiceException


@dataclass
class Runtime:
    slots: asyncio.Semaphore
    failures: int = 0
    blocked_until: float = 0


# Runtime state is isolated per event loop; no prompts, records or identities are cached.
_runtimes = weakref.WeakKeyDictionary()


async def bounded_model_call(call):
    loop = asyncio.get_running_loop()
    by_provider = _runtimes.setdefault(loop, {})
    key = (
        settings.AI_PROVIDER,
        settings.ASSISTANT_MODEL or settings.OPENAI_MODEL,
        settings.LLM_BASE_URL,
    )
    runtime = by_provider.setdefault(
        key, Runtime(asyncio.Semaphore(settings.ASSISTANT_MODEL_CONCURRENCY))
    )
    if runtime.blocked_until > time.monotonic():
        raise ExternalServiceException(
            "Assistant model is temporarily unavailable. Please retry shortly."
        )
    async with runtime.slots:
        if runtime.blocked_until > time.monotonic():
            raise ExternalServiceException(
                "Assistant model is temporarily unavailable. Please retry shortly."
            )
        try:
            result = await asyncio.wait_for(call(), timeout=settings.ASSISTANT_TIMEOUT_SECONDS)
        except Exception:
            runtime.failures += 1
            if runtime.failures >= settings.ASSISTANT_CIRCUIT_FAILURES:
                runtime.blocked_until = (
                    time.monotonic() + settings.ASSISTANT_CIRCUIT_COOLDOWN_SECONDS
                )
            raise
        runtime.failures = 0
        runtime.blocked_until = 0
        return result
