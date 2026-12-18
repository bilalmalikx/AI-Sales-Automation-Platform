"""Authenticated Sales Assistant with durable, single-use human confirmations."""

import asyncio
import hashlib
import hmac
import json
from contextlib import suppress
from datetime import timedelta
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.sales_assistant import run_assistant
from app.core.config import settings
from app.core.exceptions import (
    AppBaseException,
    ConflictException,
    ExternalServiceException,
    NotFoundException,
    RateLimitException,
    ValidationException,
)
from app.core.logging import get_logger
from app.core.security import require_auth
from app.db.engine import get_engine
from app.db.session import get_db
from app.models.assistant import ChatAction, ChatRequest, Conversation
from app.schemas.assistant import Decision, ReadWorkspace, SendMessage
from app.services.assistant_intent import classify
from app.services.assistant_security import approval_digest, resolve_context, verify_approval
from app.services.assistant_tools import execute_action, preview_action, read_workspace, serial
from app.services.auth import current_user, now

router = APIRouter(
    prefix="/assistant", tags=["Sales Assistant"], dependencies=[Depends(require_auth)]
)
DB = Annotated[AsyncSession, Depends(get_db)]
logger = get_logger(__name__)


async def assistant_actor(request: Request, db: DB) -> str:
    if not settings.ASSISTANT_ENABLED:
        raise ConflictException("Sales Assistant is disabled")
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    if settings.API_TOKEN and hmac.compare_digest(token, settings.API_TOKEN):
        return "api:" + hashlib.sha256(token.encode()).hexdigest()
    if settings.AUTH_ENABLED:
        return (await current_user(request, db)).email
    return "development"


Actor = Annotated[str, Depends(assistant_actor)]


async def owned(db, identifier, actor, context=None):
    thread = await db.scalar(
        select(Conversation).where(Conversation.id == identifier, Conversation.actor == actor)
    )
    if not thread or thread.updated_at < now() - timedelta(days=settings.ASSISTANT_RETENTION_DAYS):
        raise NotFoundException("Conversation not found")
    if context and thread.authorization_role != context.role:
        raise ConflictException("Access changed. Start a new conversation.")
    return thread


def action_response(action):
    return {
        "id": str(action.id),
        "kind": action.kind,
        "status": action.status,
        "preview": action.preview,
        "expires_at": serial(action.expires_at),
        "result": action.result,
    }


async def hydrate(db, reply):
    result = dict(reply)
    result["actions"] = []
    for item in reply.get("actions", []):
        action = await db.get(ChatAction, UUID(item["id"]))
        if action:
            result["actions"].append(action_response(action))
    return result


@router.get("/conversations")
async def conversations(request: Request, db: DB, actor: Actor):
    context = await resolve_context(request, db, actor, UUID(int=0))
    context.require("read")
    rows = (
        await db.scalars(
            select(Conversation)
            .where(
                Conversation.actor == actor,
                Conversation.authorization_role == context.role,
                Conversation.updated_at
                >= now() - timedelta(days=settings.ASSISTANT_RETENTION_DAYS),
            )
            .order_by(Conversation.updated_at.desc())
            .limit(50)
        )
    ).all()
    return {
        "items": [
            {"id": str(x.id), "title": x.title, "updated_at": serial(x.updated_at)} for x in rows
        ]
    }


@router.post("/conversations", status_code=201)
async def create_conversation(request: Request, db: DB, actor: Actor):
    context = await resolve_context(request, db, actor, UUID(int=0))
    context.require("read")
    # Purge only this actor's expired history; foreign users are never touched.
    expired = select(Conversation.id).where(
        Conversation.actor == actor,
        Conversation.updated_at < now() - timedelta(days=settings.ASSISTANT_RETENTION_DAYS),
    )
    await db.execute(delete(ChatAction).where(ChatAction.conversation_id.in_(expired)))
    await db.execute(delete(ChatRequest).where(ChatRequest.conversation_id.in_(expired)))
    await db.execute(delete(Conversation).where(Conversation.id.in_(expired)))
    recent = await db.scalar(
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.actor == actor, Conversation.created_at >= now() - timedelta(minutes=1))
    )
    if recent >= 5:
        raise RateLimitException("Please wait before opening more conversations")
    thread = Conversation(actor=actor, authorization_role=context.role)
    db.add(thread)
    await db.commit()
    return {"id": str(thread.id), "title": thread.title, "turns": []}


@router.get("/conversations/{identifier}")
async def conversation(identifier: UUID, request: Request, db: DB, actor: Actor):
    context = await resolve_context(request, db, actor, identifier)
    context.require("read")
    thread = await owned(db, identifier, actor, context)
    turns = []
    for turn in thread.turns:
        copy = dict(turn)
        if copy.get("reply"):
            copy["reply"] = await hydrate(db, copy["reply"])
        turns.append(copy)
    return {"id": str(thread.id), "title": thread.title, "turns": turns}


@router.post("/conversations/{identifier}/messages")
async def message(identifier: UUID, value: SendMessage, request: Request, db: DB, actor: Actor):
    return await process_message(identifier, value, request, db, actor)


async def cancel_claim(db, identifier, client_key):
    await db.rollback()
    row = await db.scalar(
        select(ChatRequest).where(
            ChatRequest.conversation_id == identifier, ChatRequest.client_key == str(client_key)
        )
    )
    if row and row.status == "processing":
        row.status = "failed"
        await db.execute(
            update(Conversation).where(Conversation.id == identifier).values(busy_until=None)
        )
        await db.commit()


async def process_message(identifier, value, request, db, actor, emit=None):
    context = await resolve_context(request, db, actor, identifier)
    context.require("read")
    routing = classify(value.message)
    logger.info(
        "assistant_intent",
        request_id=context.request_id,
        intent=routing.intent.value,
        injection_signal=routing.injection_signal,
        version="intent-v1",
    )
    thread = await owned(db, identifier, actor, context)
    prior = await db.scalar(
        select(ChatRequest).where(
            ChatRequest.conversation_id == identifier,
            ChatRequest.client_key == str(value.client_key),
        )
    )
    if prior:
        if prior.message != value.message:
            raise ConflictException("Request key belongs to a different message")
        if prior.status == "completed":
            return {"request_id": str(prior.id), "reply": await hydrate(db, prior.result)}
        if prior.status == "processing" and thread.busy_until and thread.busy_until > now():
            raise ConflictException(
                "This message is still processing. Reload the conversation shortly."
            )
    if len(thread.turns) >= 100:
        raise ConflictException("This conversation is full. Start a new conversation.")
    recent = await db.scalar(
        select(func.count())
        .select_from(ChatRequest)
        .join(Conversation, ChatRequest.conversation_id == Conversation.id)
        .where(Conversation.actor == actor, ChatRequest.created_at >= now() - timedelta(minutes=1))
    )
    if recent >= 10:
        raise RateLimitException("Assistant message limit reached. Please wait a minute.")
    lease = now() + timedelta(
        seconds=settings.ASSISTANT_MAX_LLM_CALLS * settings.ASSISTANT_TIMEOUT_SECONDS + 40
    )
    claim = await db.execute(
        update(Conversation)
        .where(
            Conversation.id == identifier,
            or_(Conversation.busy_until.is_(None), Conversation.busy_until < now()),
        )
        .values(busy_until=lease)
    )
    if not claim.rowcount:
        raise ConflictException("Another message is processing in this conversation")
    request_row = prior or ChatRequest(
        conversation_id=identifier, client_key=str(value.client_key), message=value.message
    )
    request_row.status = "processing"
    db.add(request_row)
    try:
        await db.commit()
    except asyncio.CancelledError:
        await cancel_claim(db, identifier, value.client_key)
        raise
    request_id = request_row.id
    history = list(thread.turns)
    pending = []

    async def read(**kwargs):
        current = await resolve_context(request, db, actor, identifier)
        current.require("read")
        if kwargs.get("resource") == "analytics":
            current.require("analytics")
        if kwargs.get("resource") in {"integrations", "jobs"}:
            current.require("admin")
        arguments = ReadWorkspace.model_validate(kwargs)
        if arguments.resource == "analytics":
            requested = routing.resources & {
                "leads",
                "emails",
                "inbox",
                "meetings",
                "campaigns",
                "followups",
            }
            # The backend owns scope; model-supplied metrics cannot expand it.
            arguments.metrics = sorted(requested) if requested else None
        return await read_workspace(db, arguments)

    async def propose(kind, parameters):
        current = await resolve_context(request, db, actor, identifier)
        current.require("propose")
        if len(pending) >= 3:
            raise ValidationException("At most three action previews per message")
        if len(json.dumps(parameters)) > 30000:
            raise ValidationException("Action parameters are too large")
        args, preview = await preview_action(db, kind, parameters)
        action = ChatAction(
            conversation_id=identifier,
            request_id=request_id,
            kind=kind,
            parameters=args,
            preview=preview,
            expires_at=now() + timedelta(minutes=15),
        )
        db.add(action)
        await db.flush()
        action.approval_digest = approval_digest(current, action)
        pending.append(action)
        return {
            "status": "awaiting_human_confirmation",
            "action_id": str(action.id),
            "preview": preview,
            "note": "Not executed. A separate human confirmation is required.",
        }

    async def secured_emit(kind, data):
        if kind in {"presentation", "reset"}:
            current = await resolve_context(request, db, actor, identifier)
            current.require("read")
            if current.role != context.role:
                raise ConflictException("Access changed. Start a new conversation.")
        await emit(kind, data)

    try:
        reply = await asyncio.wait_for(
            run_assistant(
                history,
                value.message,
                read,
                propose,
                permissions=context.permissions,
                emit=secured_emit if emit else None,
            ),
            timeout=settings.ASSISTANT_MAX_LLM_CALLS * settings.ASSISTANT_TIMEOUT_SECONDS + 15,
        )
        final_context = await resolve_context(request, db, actor, identifier)
        final_context.require("read")
        if final_context.role != context.role:
            raise ConflictException("Access changed. Start a new conversation.")
        reply["actions"] = [action_response(x) for x in pending]
        request_row.result, request_row.status = reply, "completed"
        thread.title = thread.title if history else value.message[:100]
        thread.turns = [
            *history,
            {"role": "user", "content": value.message},
            {
                "role": "assistant",
                "content": json.dumps(
                    {"presentation": reply["presentation"], "evidence": reply["evidence"]},
                    default=str,
                )[:8000],
                "reply": reply,
            },
        ]
        thread.busy_until = None
        await db.commit()
    except asyncio.CancelledError:
        await cancel_claim(db, identifier, value.client_key)
        raise
    except Exception as exc:
        await db.rollback()
        row = await db.get(ChatRequest, request_id)
        row.status = "failed"
        await db.execute(
            update(Conversation).where(Conversation.id == identifier).values(busy_until=None)
        )
        await db.commit()
        logger.warning("assistant_request_failed", error_type=type(exc).__name__)
        raise ExternalServiceException(
            "Sales Assistant could not complete this message. No proposed action was executed. Please retry or use the workspace pages."
        ) from None
    return {"request_id": str(request_id), "reply": reply}


@router.post("/conversations/{identifier}/messages/stream")
async def stream_message(
    identifier: UUID, value: SendMessage, request: Request, db: DB, actor: Actor
):
    # Authentication and ownership fail with HTTP status before SSE headers are sent.
    context = await resolve_context(request, db, actor, identifier)
    context.require("read")
    await owned(db, identifier, actor, context)

    async def events():
        queue = asyncio.Queue(maxsize=16)

        async def emit(kind, data):
            await queue.put((kind, data))

        async def produce():
            # Own the session for the full stream; do not rely on FastAPI dependency teardown timing.
            async with async_sessionmaker(get_engine(), expire_on_commit=False)() as session:
                try:
                    await emit("status", {"stage": "thinking"})
                    result = await process_message(identifier, value, request, session, actor, emit)
                    current = await resolve_context(request, session, actor, identifier)
                    current.require("read")
                    await owned(session, identifier, actor, current)
                    await emit("done", result)
                except asyncio.CancelledError:
                    raise
                except AppBaseException as exc:
                    await emit("error", {"message": exc.message, "code": exc.error_code})
                except Exception as exc:
                    logger.warning("assistant_stream_failed", error_type=type(exc).__name__)
                    await emit(
                        "error",
                        {
                            "message": "The response could not be completed. Please retry.",
                            "code": "STREAM_FAILED",
                        },
                    )

        task = asyncio.create_task(produce())
        try:
            while True:
                try:
                    kind, data = await asyncio.wait_for(queue.get(), timeout=10)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield (
                    "event: "
                    + kind
                    + "\ndata: "
                    + json.dumps(data, ensure_ascii=False, default=str)
                    + "\n\n"
                )
                if kind in {"done", "error"}:
                    break
        finally:
            with anyio.CancelScope(shield=True):
                if not task.done():
                    task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


async def owned_action(db, identifier, actor):
    action = await db.scalar(
        select(ChatAction)
        .join(Conversation, ChatAction.conversation_id == Conversation.id)
        .where(ChatAction.id == identifier, Conversation.actor == actor)
    )
    if not action:
        raise NotFoundException("Action not found")
    return action


@router.get("/actions/{identifier}")
async def get_action(identifier: UUID, request: Request, db: DB, actor: Actor):
    action = await owned_action(db, identifier, actor)
    context = await resolve_context(request, db, actor, action.conversation_id)
    context.require("read")
    await owned(db, action.conversation_id, actor, context)
    return action_response(action)


@router.post("/actions/{identifier}")
async def decide(identifier: UUID, value: Decision, request: Request, db: DB, actor: Actor):
    action = await owned_action(db, identifier, actor)
    context = await resolve_context(request, db, actor, action.conversation_id)
    logger.info(
        "assistant_approval_decision",
        request_id=context.request_id,
        operation_id=str(identifier),
        decision=value.decision,
        kind=action.kind,
    )
    if value.decision == "confirm":
        context.require("execute")
    if action.status != "pending":
        if value.decision == "confirm" and action.status in {
            "executing",
            "executed",
            "failed",
            "uncertain",
        }:
            return action_response(action)
        if value.decision == "cancel" and action.status == "cancelled":
            return action_response(action)
        raise ConflictException("This preview is no longer pending")
    if action.expires_at <= now():
        action.status = "expired"
        await db.commit()
        raise ConflictException("This preview expired. Ask for a fresh preview.")
    if value.decision == "confirm" and not value.acknowledged:
        raise ValidationException(
            "Review the complete preview and acknowledge it before confirming"
        )
    if value.decision == "confirm":
        verify_approval(context, action)
    desired = "cancelled" if value.decision == "cancel" else "executing"
    claim = await db.execute(
        update(ChatAction)
        .where(
            ChatAction.id == identifier,
            ChatAction.status == "pending",
            ChatAction.expires_at > now(),
        )
        .values(status=desired)
    )
    if not claim.rowcount:
        raise ConflictException("Another request already handled this preview")
    await db.commit()
    if desired == "cancelled":
        return action_response(action)
    # Claim is durable before any service can commit. A repeated click cannot execute twice.
    try:
        verify_approval(await resolve_context(request, db, actor, action.conversation_id), action)
        result = await execute_action(db, action)
        action.result, action.status = result, "executed"
        logger.info(
            "assistant_action_saved",
            request_id=context.request_id,
            operation_id=str(identifier),
            kind=action.kind,
            backend_status=result.get("status"),
        )
        await db.commit()
    except AppBaseException as exc:
        await db.rollback()
        action = await db.get(ChatAction, identifier)
        action.status, action.result = "failed", {"description": exc.message}
        await db.commit()
    except Exception as exc:
        await db.rollback()
        action = await db.get(ChatAction, identifier)
        action.status, action.result = (
            "uncertain",
            {
                "description": "Execution could not be confirmed. Check the workspace before proposing another action; do not repeat a send."
            },
        )
        await db.commit()
        logger.warning("assistant_action_uncertain", error_type=type(exc).__name__)
    return action_response(action)


@router.delete("/conversations/{identifier}", status_code=204)
async def delete_conversation(identifier: UUID, request: Request, db: DB, actor: Actor):
    context = await resolve_context(request, db, actor, identifier)
    thread = await owned(db, identifier, actor)
    if thread.busy_until and thread.busy_until > now():
        raise ConflictException("Wait for the current message before deleting this conversation")
    await db.execute(delete(ChatAction).where(ChatAction.conversation_id == identifier))
    await db.execute(delete(ChatRequest).where(ChatRequest.conversation_id == identifier))
    await db.delete(thread)
    await db.commit()
    logger.info("assistant_history_deleted", request_id=context.request_id)
