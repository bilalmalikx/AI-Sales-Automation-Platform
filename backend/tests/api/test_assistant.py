"""Exercise the real LangGraph loop, persisted chat, tools and confirmation boundary."""

import json
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from langchain_core.messages import AIMessage

from app.agents import sales_assistant as agent
from app.api.v1.assistant import assistant_actor
from app.core.config import settings
from app.models.assistant import ChatAction
from app.services.auth import now
from tests.api.test_discovery import providers  # noqa: F401
from tests.api.test_sales import BASE, approve, campaign, lead, workflow

CHAT = BASE + "/assistant"


def thread(client):
    response = client.post(CHAT + "/conversations")
    assert response.status_code == 201, response.text
    return response.json()["id"]


def send(client, identifier, text="Show leads", key=None):
    return client.post(
        f"{CHAT}/conversations/{identifier}/messages",
        json={"message": text, "client_key": key or str(uuid4())},
    )


def script(monkeypatch, *calls):
    turns = iter(
        [
            AIMessage(
                content="",
                tool_calls=[{"name": name, "args": args, "id": str(uuid4()), "type": "tool_call"}],
            )
            for name, args in calls
        ]
        + [
            AIMessage(
                content=json.dumps(
                    {
                        "title": "A clear next step",
                        "summary": "Review the actual workspace records below.",
                        "highlights": ["Human review first"],
                    }
                )
            )
        ]
    )

    async def planner(messages, tools):
        return next(turns)

    monkeypatch.setattr(agent, "model_turn", planner)


def proposal(client, monkeypatch, kind, parameters):
    script(monkeypatch, ("propose_action", {"kind": kind, "parameters": parameters}))
    response = send(client, thread(client), "Prepare this action")
    assert response.status_code == 200, response.text
    actions = response.json()["reply"]["actions"]
    assert len(actions) == 1, response.text
    return actions[0]


def decide(client, action, decision="confirm", acknowledged=True):
    return client.post(
        f"{CHAT}/actions/{action['id']}", json={"decision": decision, "acknowledged": acknowledged}
    )


def alter(client, identifier, **values):
    async def change():
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.db.engine import get_engine

        async with async_sessionmaker(get_engine(), expire_on_commit=False)() as db:
            row = await db.get(ChatAction, UUID(identifier))
            for key, value in values.items():
                setattr(row, key, value)
            await db.commit()

    client.portal.call(change)


def test_local_real_reads_and_idempotency(client):
    lead(client)
    identifier, key = thread(client), str(uuid4())
    first = send(client, identifier, key=key)
    assert first.status_code == 200, first.text
    reply = first.json()["reply"]
    assert reply["engine"] == "LangGraph · LangChain"
    assert reply["mode"] == "local"
    assert reply["evidence"][0]["total"] == 1
    assert reply["evidence"][0]["records"][0]["fields"][0]["value"] == "alex@example.com"
    assert send(client, identifier, key=key).json() == first.json()
    assert len(client.get(f"{CHAT}/conversations/{identifier}").json()["turns"]) == 2
    assert send(client, identifier, "Different payload", key).status_code == 409


@pytest.mark.parametrize(
    "resource",
    [
        "analytics",
        "integrations",
        "leads",
        "lead_detail",
        "campaigns",
        "emails",
        "inbox",
        "followups",
        "meetings",
        "discovery",
        "prospects",
        "workflows",
        "jobs",
    ],
)
def test_all_read_tools(client, monkeypatch, resource):
    script(monkeypatch, ("workspace_data", {"resource": resource}))
    response = send(client, thread(client), f"Show {resource}")
    assert response.status_code == 200, response.text
    assert response.json()["reply"]["trace"][0]["status"] == "completed"
    assert len(response.json()["reply"]["evidence"]) == 1


def test_campaign_requires_ack_and_executes_once(client, monkeypatch):
    action = proposal(
        client,
        monkeypatch,
        "create_campaign",
        {
            "name": "Reviewed campaign",
            "audience": "UK restaurants",
            "offer": "Mobile app consultation",
        },
    )
    assert client.get(BASE + "/campaigns").json()["total"] == 0
    assert decide(client, action, acknowledged=False).status_code == 422
    response = decide(client, action)
    assert response.json()["status"] == "executed", response.text
    assert decide(client, action).json()["result"] == response.json()["result"]
    assert client.get(BASE + "/campaigns").json()["total"] == 1
    assert client.get(f"{CHAT}/actions/{action['id']}").json()["status"] == "executed"


@pytest.mark.parametrize("cancel", [True, False])
def test_cancel_or_expire_never_executes(client, monkeypatch, cancel):
    action = proposal(
        client,
        monkeypatch,
        "create_campaign",
        {"name": "No execution", "audience": "UK", "offer": "App"},
    )
    if cancel:
        assert decide(client, action, "cancel").json()["status"] == "cancelled"
        assert decide(client, action, "cancel").json()["status"] == "cancelled"
        assert decide(client, action).status_code == 409
    else:
        alter(client, action["id"], expires_at=now() - timedelta(seconds=1))
        assert decide(client, action).status_code == 409
    assert client.get(BASE + "/campaigns").json()["total"] == 0


def test_private_history_and_actions(client, test_app, monkeypatch):
    action = proposal(
        client,
        monkeypatch,
        "create_campaign",
        {"name": "Private", "audience": "UK", "offer": "App"},
    )
    own = client.get(CHAT + "/conversations").json()["items"][0]["id"]
    test_app.dependency_overrides[assistant_actor] = lambda: "other-member"
    try:
        assert client.get(CHAT + "/conversations").json()["items"] == []
        assert client.get(f"{CHAT}/conversations/{own}").status_code == 404
        assert send(client, own).status_code == 404
        assert decide(client, action).status_code == 404
        assert client.get(f"{CHAT}/actions/{action['id']}").status_code == 404
    finally:
        test_app.dependency_overrides.pop(assistant_actor)


def test_model_failure_rolls_back_previews_and_can_retry(client, monkeypatch):
    identifier, key = thread(client), str(uuid4())

    async def broken(messages, tools):
        raise RuntimeError("private provider response")

    monkeypatch.setattr(agent, "model_turn", broken)
    response = send(client, identifier, key=key)
    assert response.status_code == 502, response.text
    assert "private provider response" not in response.text
    assert client.get(f"{CHAT}/conversations/{identifier}").json()["turns"] == []
    script(monkeypatch, ("workspace_data", {"resource": "analytics"}))
    assert send(client, identifier, key=key).status_code == 200


def test_tool_budget_and_invalid_tool_are_bounded(client, monkeypatch):
    monkeypatch.setattr(settings, "ASSISTANT_MAX_LLM_CALLS", 2)

    async def loop(messages, tools):
        return AIMessage(
            content="",
            tool_calls=[{"name": "run_shell", "args": {}, "id": str(uuid4()), "type": "tool_call"}],
        )

    monkeypatch.setattr(agent, "model_turn", loop)
    response = send(client, thread(client))
    assert response.status_code == 200
    reply = response.json()["reply"]
    assert reply["model_calls"] == 2
    assert reply["trace"][0]["status"] == "rejected"
    assert reply["actions"] == []


def test_invalid_action_is_rejected_inside_graph(client, monkeypatch):
    script(
        monkeypatch,
        ("propose_action", {"kind": "discover_businesses", "parameters": {"mode": "dataset"}}),
    )
    response = send(client, thread(client))
    assert response.status_code == 200
    assert response.json()["reply"]["actions"] == []
    assert response.json()["reply"]["trace"][0]["status"] == "rejected"


def test_draft_approval_send_and_revision_guard(client, monkeypatch, drain):
    contact = lead(client)
    c = campaign(client, [contact["id"]])
    draft = workflow(client, drain, contact, c)
    args = {"identifier": draft["id"], "expected_revision": draft["revision"]}
    action = proposal(client, monkeypatch, "approve_email", args)
    assert any(
        f["label"] == "Email body" and f["value"] == draft["body"]
        for f in action["preview"]["fields"]
    )
    assert decide(client, action).json()["status"] == "executed"
    action = proposal(client, monkeypatch, "send_email", args)
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    assert result["result"]["status"] == "queued"
    drain()
    assert client.get(BASE + f"/emails/{draft['id']}").json()["status"] == "sent"
    assert decide(client, action).json()["status"] == "executed"


def test_stale_draft_cannot_be_approved(client, monkeypatch, drain):
    contact = lead(client)
    c = campaign(client, [contact["id"]])
    draft = workflow(client, drain, contact, c)
    action = proposal(
        client,
        monkeypatch,
        "approve_email",
        {"identifier": draft["id"], "expected_revision": draft["revision"]},
    )
    edit = client.put(
        BASE + f"/emails/{draft['id']}",
        json={"subject": "Updated", "body": "New message", "expected_revision": draft["revision"]},
    )
    assert edit.status_code == 200, edit.text
    result = decide(client, action).json()
    assert result["status"] == "failed", result
    assert "changed" in result["result"]["description"]


def test_auth_disable_and_validation(client, monkeypatch):
    assert client.post(CHAT + "/conversations/not-a-uuid/messages", json={}).status_code == 422
    monkeypatch.setattr(settings, "ASSISTANT_ENABLED", False)
    assert client.get(CHAT + "/conversations").status_code == 409


def test_conversation_creation_limit(client):
    for _ in range(5):
        thread(client)
    assert client.post(CHAT + "/conversations").status_code == 429


def test_campaign_status_and_outreach_workflow(client, monkeypatch, drain):
    contact = lead(client)
    c = campaign(client, [contact["id"]], status="draft")
    action = proposal(
        client, monkeypatch, "set_campaign_status", {"identifier": c["id"], "status": "active"}
    )
    assert decide(client, action).json()["status"] == "executed"
    action = proposal(
        client, monkeypatch, "prepare_outreach", {"campaign_id": c["id"], "lead_id": contact["id"]}
    )
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    drain()
    assert (
        client.get(BASE + f"/workflows/{result['result']['id']}").json()["status"] == "needs_review"
    )


def test_reply_and_edit_are_drafts_only(client, monkeypatch, drain):
    contact = lead(client)
    c = campaign(client, [contact["id"]])
    draft = workflow(client, drain, contact, c)
    action = proposal(
        client,
        monkeypatch,
        "edit_draft",
        {
            "identifier": draft["id"],
            "expected_revision": draft["revision"],
            "subject": "A useful app idea",
            "body": "Hello Alex, would you like to discuss a mobile app for your studio?",
        },
    )
    assert decide(client, action).json()["status"] == "executed"
    assert client.get(BASE + f"/emails/{draft['id']}").json()["revision"] == 2
    action = proposal(
        client,
        monkeypatch,
        "reply",
        {
            "lead_id": contact["id"],
            "subject": "Thanks for your interest",
            "body": "Happy to discuss. Which time suits you?",
        },
    )
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    assert result["result"]["status"] == "approved"
    drain()
    assert client.get(BASE + f"/emails/{result['result']['id']}").json()["status"] != "sent"


def test_followup_and_calendar_actions_use_real_services(client, monkeypatch, drain):
    contact = lead(client)
    c = campaign(client, [contact["id"]])
    draft = workflow(client, drain, contact, c)
    approve(client, draft)
    assert client.post(BASE + f"/emails/{draft['id']}/send").status_code == 202
    drain()
    at = (now() + timedelta(days=3)).replace(microsecond=0).isoformat() + "Z"
    action = proposal(
        client,
        monkeypatch,
        "schedule_followup",
        {"lead_id": contact["id"], "campaign_id": c["id"], "due_at": at},
    )
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    action = proposal(
        client, monkeypatch, "cancel_followup", {"identifier": result["result"]["id"]}
    )
    assert decide(client, action).json()["result"]["status"] == "cancelled"
    action = proposal(
        client,
        monkeypatch,
        "book_meeting",
        {"lead_id": contact["id"], "start_at": at, "timezone": "UTC"},
    )
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    meeting_id = result["result"]["id"]
    drain()
    meeting = client.get(BASE + f"/meetings/{meeting_id}").json()
    later = (now() + timedelta(days=4)).replace(microsecond=0).isoformat() + "Z"
    action = proposal(
        client,
        monkeypatch,
        "reschedule_meeting",
        {
            "identifier": meeting_id,
            "expected_revision": meeting["revision"],
            "lead_id": contact["id"],
            "start_at": later,
            "timezone": "UTC",
        },
    )
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    meeting = client.get(BASE + f"/meetings/{meeting_id}").json()
    action = proposal(
        client,
        monkeypatch,
        "cancel_meeting",
        {"identifier": meeting_id, "expected_revision": meeting["revision"]},
    )
    assert decide(client, action).json()["result"]["status"] == "cancelled"


def test_filtered_read_records_after_workflow(client, monkeypatch, drain):
    contact = lead(client)
    c = campaign(client, [contact["id"]])
    workflow(client, drain, contact, c)
    for resource in ["campaigns", "emails", "workflows", "jobs", "lead_detail"]:
        script(monkeypatch, ("workspace_data", {"resource": resource}))
        response = send(client, thread(client), f"Show {resource}")
        assert response.status_code == 200, response.text
        assert response.json()["reply"]["evidence"][0]["records"]


def test_cookie_auth_and_origin_required(client, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db.engine import get_engine
    from app.models.auth import Session, User
    from app.services.auth import digest

    async def seed():
        async with async_sessionmaker(get_engine(), expire_on_commit=False)() as db:
            db.add(User(email="owner@example.com", verified=True))
            await db.flush()
            db.add(
                Session(
                    token_hash=digest("qa-session"),
                    user_email="owner@example.com",
                    expires_at=now() + timedelta(hours=1),
                )
            )
            await db.commit()

    client.portal.call(seed)
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "AUTH_FRONTEND_URL", "http://localhost:4202")
    assert client.get(CHAT + "/conversations").status_code == 401
    client.cookies.set("skilledhat_session", "qa-session")
    try:
        assert client.get(CHAT + "/conversations").status_code == 200
        assert (
            client.post(
                CHAT + "/conversations", headers={"Origin": "https://untrusted.example"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                CHAT + "/conversations", headers={"Origin": "http://localhost:4202"}
            ).status_code
            == 201
        )
    finally:
        client.cookies.clear()


def test_pending_previews_roll_back_on_later_model_failure(client, monkeypatch):
    step = 0

    async def fail_after_preview(messages, tools):
        nonlocal step
        step += 1
        if step == 1:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "propose_action",
                        "args": {
                            "kind": "create_campaign",
                            "parameters": {"name": "Rollback", "audience": "UK", "offer": "App"},
                        },
                        "id": "rollback-preview",
                        "type": "tool_call",
                    }
                ],
            )
        raise RuntimeError("Provider failure after tool")

    monkeypatch.setattr(agent, "model_turn", fail_after_preview)
    identifier = thread(client)
    assert send(client, identifier).status_code == 502

    async def count():
        from sqlalchemy import func, select
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.db.engine import get_engine

        async with async_sessionmaker(get_engine())() as db:
            return await db.scalar(select(func.count()).select_from(ChatAction))

    assert client.portal.call(count) == 0
    assert client.get(BASE + "/campaigns").json()["total"] == 0


@pytest.mark.usefixtures("providers")
def test_discovery_confirmation_to_prospect_and_outreach(client, monkeypatch, drain):
    action = proposal(
        client,
        monkeypatch,
        "discover_businesses",
        {
            "industry": "car wash",
            "location": "London",
            "country": "GB",
            "limit": 5,
            "generate_drafts": False,
        },
    )
    assert "paid" in action["preview"]["description"]
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    drain()
    run_id = result["result"]["id"]
    script(monkeypatch, ("workspace_data", {"resource": "prospects", "identifier": run_id}))
    response = send(client, thread(client), "Show prospects")
    records = response.json()["reply"]["evidence"][0]["records"]
    assert records and records[0]["title"] == "Studio Wash"
    c = campaign(client, [], status="draft")
    action = proposal(
        client,
        monkeypatch,
        "prepare_outreach",
        {"campaign_id": c["id"], "prospect_id": records[0]["id"]},
    )
    result = decide(client, action).json()
    assert result["status"] == "executed", result
    drain()
    assert (
        client.get(BASE + f"/workflows/{result['result']['id']}").json()["status"] == "needs_review"
    )


def test_changed_discovery_charge_cap_requires_new_preview(client, monkeypatch):
    action = proposal(
        client,
        monkeypatch,
        "discover_businesses",
        {"industry": "restaurant", "location": "London", "country": "GB", "limit": 5},
    )
    monkeypatch.setattr(settings, "DISCOVERY_RUN_BUDGET_USD", 1.5)
    result = decide(client, action).json()
    assert result["status"] == "failed"
    assert "cap changed" in result["result"]["description"]
    assert client.get(BASE + "/discovery/runs").json()["total"] == 0


def test_related_record_filters(client, monkeypatch, drain):
    contact = lead(client)
    other = lead(client, "other@example.com")
    c = campaign(client, [contact["id"]])
    workflow(client, drain, contact, c)
    for identifier, total in [(contact["id"], 1), (other["id"], 0)]:
        script(
            monkeypatch,
            (
                "workspace_data",
                {"resource": "emails", "lead_id": identifier, "campaign_id": c["id"]},
            ),
        )
        response = send(client, thread(client), "Show emails")
        assert response.json()["reply"]["evidence"][0]["total"] == total
    script(
        monkeypatch,
        ("workspace_data", {"resource": "inbox", "lead_id": contact["id"], "intent": "interested"}),
    )
    assert send(client, thread(client), "Show inbox").json()["reply"]["evidence"][0]["total"] == 0


def test_changed_recipient_invalidates_email_preview(client, monkeypatch, drain):
    contact = lead(client)
    c = campaign(client, [contact["id"]])
    draft = workflow(client, drain, contact, c)
    action = proposal(
        client,
        monkeypatch,
        "approve_email",
        {"identifier": draft["id"], "expected_revision": draft["revision"]},
    )

    async def change_recipient():
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.db.engine import get_engine
        from app.models.domain import Lead

        async with async_sessionmaker(get_engine(), expire_on_commit=False)() as db:
            row = await db.get(Lead, UUID(contact["id"]))
            row.email = "changed@example.com"
            await db.commit()

    client.portal.call(change_recipient)
    result = decide(client, action).json()
    assert result["status"] == "failed"
    assert "Recipient changed" in result["result"]["description"]
