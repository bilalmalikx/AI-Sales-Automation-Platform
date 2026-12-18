"""Server-owned assistant context. This does not claim multi-tenant isolation."""

import hashlib
import hmac
import json
from dataclasses import dataclass
from uuid import UUID, uuid4

from app.core.config import settings
from app.core.exceptions import ForbiddenException
from app.core.logging import get_logger
from app.services.auth import current_user
from app.services.authorization import permissions_for

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ExecutionContext:
    actor: str
    role: str
    permissions: frozenset[str]
    request_id: str
    conversation_id: UUID
    # Existing schema has exactly one workspace. Never accept a caller's tenant ID.
    workspace: str = "legacy-single-company"

    def require(self, permission):
        if permission not in self.permissions:
            logger.warning(
                "assistant_authorization_denied",
                request_id=self.request_id,
                actor_hash=hashlib.sha256(self.actor.encode()).hexdigest()[:16],
                permission=permission,
            )
            raise ForbiddenException("This assistant operation is not permitted")


async def resolve_context(request, db, actor, conversation_id):
    role = "owner"
    if settings.AUTH_ENABLED and not actor.startswith("api:"):
        # Reuse the actual revocable cookie session, not model arguments or headers.
        user = await current_user(request, db)
        if user.email != actor:
            raise ForbiddenException()
        await db.refresh(user)
        role = user.role
    permissions = permissions_for(role)
    return ExecutionContext(
        actor,
        role,
        permissions,
        getattr(request.state, "request_id", str(uuid4())),
        conversation_id,
    )


def approval_digest(context, action):
    payload = json.dumps(
        {
            "actor": context.actor,
            "workspace": context.workspace,
            "role": context.role,
            "conversation": str(context.conversation_id),
            "operation": str(action.id),
            "kind": action.kind,
            "parameters": action.parameters,
            "preview": action.preview,
            "expires": action.expires_at.isoformat(),
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()


def verify_approval(context, action):
    context.require("execute")
    if not action.approval_digest or not hmac.compare_digest(
        action.approval_digest, approval_digest(context, action)
    ):
        raise ForbiddenException("Approval changed or access changed. Request a fresh preview.")
