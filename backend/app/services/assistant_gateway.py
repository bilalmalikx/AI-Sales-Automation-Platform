"""Bounded allowlisted graph gateway; actual authority is revalidated by API closures."""

import asyncio
import json
from dataclasses import dataclass

from app.core.exceptions import ValidationException


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    permission: str
    risk: str
    approval_required: bool
    timeout_seconds: int
    max_result_bytes: int


POLICIES = {
    "workspace_data": ToolPolicy("read", "confidential_read", False, 15, 64000),
    # This only prepares a proposal. Execution is a separate authenticated request.
    "propose_action": ToolPolicy("propose", "preview_only", True, 15, 64000),
}


async def invoke(name, tool, arguments, permissions):
    policy = POLICIES.get(name)
    if policy is None or policy.permission not in permissions:
        raise ValidationException("Tool is not permitted")
    try:
        result = await asyncio.wait_for(tool.ainvoke(arguments), timeout=policy.timeout_seconds)
    except TimeoutError:
        raise ValidationException("Tool timed out. No execution was confirmed.") from None
    if len(json.dumps(result, default=str).encode()) > policy.max_result_bytes:
        raise ValidationException("Result is too large. Ask a narrower question.")
    return result
