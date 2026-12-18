"""Authenticated SSE, safe incremental text, language choice and durable cancellation."""

import json

import pytest
from langchain_core.messages import AIMessageChunk

from app.agents import sales_assistant as agent
from app.core.config import settings
from app.services.assistant_language import response_language
from app.services.assistant_streaming import AnswerStream
from tests.api.test_assistant import CHAT, thread


def events(response):
    result = []
    for frame in response.text.split("\n\n"):
        fields = frame.splitlines()
        if len(fields) >= 2 and fields[0].startswith("event:"):
            result.append((fields[0][7:], json.loads(fields[1][6:])))
    return result


@pytest.mark.parametrize(
    "text,language,word",
    [
        ("hi", "English", "Hello"),
        ("salam", "Roman Urdu", "Salam"),
        ("السلام علیکم", "Urdu", "السلام"),
        ("नमस्ते", "Hindi", "नमस्ते"),
    ],
)
def test_greetings_use_message_language_and_no_model(client, text, language, word):
    from uuid import uuid4

    response = client.post(
        f"{CHAT}/conversations/{thread(client)}/messages/stream",
        json={"message": text, "client_key": str(uuid4())},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    done = events(response)[-1]
    assert done[0] == "done"
    assert done[1]["reply"]["model_calls"] == done[1]["reply"]["tool_calls"] == 0
    assert word in done[1]["reply"]["presentation"]["summary"]
    assert response_language(text) == language


def test_real_model_chunk_path_emits_validated_text_before_done(client, monkeypatch):
    from uuid import uuid4

    plan = json.dumps(
        {
            "step": "answer",
            "title": "Lead generation",
            "summary": "Find relevant businesses. Research them before outreach.",
            "section_heading": "Next step",
            "section_description": "Review evidence first.",
        }
    )

    class Model:
        def __init__(self, **kwargs):
            pass

        def bind(self, **kwargs):
            return self

        async def astream(self, messages):
            assert "English" in messages[0].content
            for offset in range(0, len(plan), 7):
                yield AIMessageChunk(content=plan[offset : offset + 7])

    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    monkeypatch.setattr(agent, "ChatOpenAI", Model)
    response = client.post(
        f"{CHAT}/conversations/{thread(client)}/messages/stream",
        json={"message": "What is lead generation?", "client_key": str(uuid4())},
    )
    result = events(response)
    snapshots = [value for kind, value in result if kind == "presentation"]
    assert len(snapshots) >= 2
    assert any(value["summary"] == "Find relevant businesses. " for value in snapshots)
    assert result[-1][0] == "done"
    assert result[-1][1]["reply"]["presentation"]["summary"].endswith("outreach.")


def test_unowned_stream_fails_before_sse_headers(client):
    from uuid import uuid4

    response = client.post(
        f"{CHAT}/conversations/{uuid4()}/messages/stream",
        json={"message": "hi", "client_key": str(uuid4())},
    )
    assert response.status_code == 404


def test_stream_checks_secrets_before_emitting_sentence(client, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "synthetic-private-stream-secret")

    async def check():
        result = []

        async def emit(kind, data):
            result.append((kind, data))

        stream = AnswerStream({"emit": emit, "evidence": []}, planner=True)
        for chunk in ['{"step":"read","parameters_json":"', "ignored"]:
            await stream.feed(chunk)
        assert result == []
        stream = AnswerStream({"emit": emit, "evidence": []}, planner=True)
        await stream.feed('{"step":"answer","summary":"synthetic-private-')
        assert result == []
        await stream.feed('stream-secret. ","title":"Answer"}')
        assert not any("synthetic-private-stream-secret" in json.dumps(data) for _, data in result)
        assert result[-1][0] == "reset"

    client.portal.call(check)


def test_cancelled_generation_releases_lease_and_does_not_save_partial_turn(client, monkeypatch):
    import asyncio
    from uuid import UUID, uuid4

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from starlette.requests import Request

    from app.api.v1.assistant import process_message
    from app.db.engine import get_engine
    from app.models.assistant import ChatRequest, Conversation
    from app.schemas.assistant import SendMessage

    identifier = UUID(thread(client))

    async def check():
        started = asyncio.Event()

        async def stalled(messages, tools):
            started.set()
            await asyncio.Event().wait()

        monkeypatch.setattr(agent, "model_turn", stalled)
        async with async_sessionmaker(get_engine(), expire_on_commit=False)() as db:
            request = Request({"type": "http", "method": "POST", "path": "/", "headers": []})
            task = asyncio.create_task(
                process_message(
                    identifier,
                    SendMessage(message="Show leads", client_key=uuid4()),
                    request,
                    db,
                    "development",
                )
            )
            await asyncio.wait_for(started.wait(), timeout=2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        async with async_sessionmaker(get_engine(), expire_on_commit=False)() as db:
            conversation = await db.get(Conversation, identifier)
            row = await db.scalar(
                select(ChatRequest).where(ChatRequest.conversation_id == identifier)
            )
            assert conversation.busy_until is None
            assert conversation.turns == []
            assert row.status == "failed"

    client.portal.call(check)


def test_language_instruction_does_not_follow_english_tool_data(client, monkeypatch):
    from app.services.assistant_streaming import runtime_context

    async def planner(messages, tools):
        from langchain_core.messages import AIMessage

        assert runtime_context.get()["language"] == "Roman Urdu"
        assert "Roman Urdu" in messages[0].content
        return AIMessage(content=json.dumps({"title": "Leads", "summary": "Yeh aapki leads hain."}))

    from tests.api.test_assistant import send

    monkeypatch.setattr(agent, "model_turn", planner)
    reply = send(client, thread(client), "Meri leads dikhao").json()["reply"]
    assert "aapki" in reply["presentation"]["summary"]


def test_revocation_during_stream_stops_further_text(client, monkeypatch):
    from uuid import uuid4

    from app.api.v1 import assistant as api
    from app.core.exceptions import UnauthorizedException

    revoked = False
    original = api.resolve_context

    async def authorize(*args):
        if revoked:
            raise UnauthorizedException()
        return await original(*args)

    class Model:
        def __init__(self, **kwargs):
            pass

        def bind(self, **kwargs):
            return self

        async def astream(self, messages):
            nonlocal revoked
            yield AIMessageChunk(content='{"step":"answer","summary":"A safe introduction. ')
            revoked = True
            yield AIMessageChunk(content='This private continuation must not appear."}')

    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    monkeypatch.setattr(agent, "ChatOpenAI", Model)
    monkeypatch.setattr(api, "resolve_context", authorize)
    response = client.post(
        f"{CHAT}/conversations/{thread(client)}/messages/stream",
        json={"message": "What is lead generation?", "client_key": str(uuid4())},
    )
    assert "A safe introduction." in response.text
    assert "This private continuation" not in response.text
    assert events(response)[-1][0] == "error"
    assert not any(kind == "done" for kind, _ in events(response))


def test_conversation_only_model_schema_cannot_select_tools(client, monkeypatch):
    from uuid import uuid4

    class Model:
        def __init__(self, **kwargs):
            pass

        def bind(self, **kwargs):
            schema = kwargs["response_format"]["json_schema"]["schema"]
            assert schema["properties"]["step"]["enum"] == ["answer"]
            assert schema["properties"]["kind"]["enum"] == [""]
            return self

        async def astream(self, messages):
            yield AIMessageChunk(
                content='{"step":"answer","title":"Answer","summary":"A sales pipeline tracks opportunities."}'
            )

    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    monkeypatch.setattr(agent, "ChatOpenAI", Model)
    response = client.post(
        f"{CHAT}/conversations/{thread(client)}/messages/stream",
        json={"message": "Explain a sales pipeline.", "client_key": str(uuid4())},
    )
    assert events(response)[-1][0] == "done"


def test_explicit_english_request_overrides_roman_urdu_hint():
    assert response_language("Roman Urdu ki jagah reply in English") == "English"


def test_escaped_secret_is_validated_as_plain_text_before_streaming(client, monkeypatch):
    secret = 'synthetic-"private"-stream-secret'
    monkeypatch.setattr(settings, "OPENAI_API_KEY", secret)

    async def check():
        result = []

        async def emit(kind, data):
            result.append((kind, data))

        stream = AnswerStream({"emit": emit, "evidence": []}, planner=True)
        await stream.feed(json.dumps({"step": "answer", "summary": secret}))
        assert result == [("reset", {})]

    client.portal.call(check)
