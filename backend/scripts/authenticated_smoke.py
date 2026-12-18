"""Disposable authenticated HTTP/worker E2E; refuses the real workspace ports/providers."""

# ruff: noqa: T201

import hashlib
import hmac
import json
import shutil
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx

BASE = "http://127.0.0.1:8003"
ORIGIN = "http://127.0.0.1:4203"
CONTAINER = "salesway-e2e-api-1"
EMAIL = "qa-owner@example.com"
PASSWORD = "SkilledhatE2E!2026-QA"
checks = []
client = httpx.Client(base_url=BASE, timeout=20, headers={"Origin": ORIGIN})


def container_python(code):
    docker = shutil.which("docker")
    assert docker, "Docker CLI is required"
    result = subprocess.run(  # noqa: S603 - only in-file code and the fixed QA container are accepted.
        [docker, "exec", CONTAINER, "python", "-c", code],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


def call(method, path, expected=200, **kwargs):
    response = client.request(method, "/api/v1" + path, **kwargs)
    assert (
        response.status_code == expected
    ), f"{method} {path}: {response.status_code} {response.text[:500]}"
    return response.json() if response.content else None


def wait(path, predicate):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        result = call("GET", path)
        if predicate(result):
            return result
        time.sleep(1)
    raise AssertionError(f"Worker timeout: {path}; last state: {result}")


def passed(name):
    checks.append(name)
    print("PASS " + name, flush=True)


configuration = container_python(
    "from app.core.config import settings; import json; print(json.dumps({'email':settings.EMAIL_PROVIDER,'calendar':settings.CALENDAR_PROVIDER,'ai':settings.AI_PROVIDER,'owner':settings.AUTH_OWNER_EMAIL,'auth':settings.AUTH_ENABLED,'delivery':settings.LIVE_DELIVERY_ENABLED}))"
)
assert configuration == {
    "email": "local",
    "calendar": "local",
    "ai": "local",
    "owner": EMAIL,
    "auth": True,
    "delivery": False,
}, configuration
call("GET", "/auth/me", expected=401)
call("GET", "/leads", expected=401)
call(
    "POST",
    "/auth/signup",
    expected=202,
    json={"name": "QA Owner", "email": EMAIL, "password": PASSWORD},
)
call("POST", "/auth/login", expected=401, json={"email": EMAIL, "password": PASSWORD})
mail = container_python("""import json,re
from pathlib import Path
from email import policy
from email.parser import BytesParser
from app.core.config import settings
for path in sorted(Path(settings.LOCAL_MAIL_DIR).glob('verification-*.eml'),key=lambda p:p.stat().st_mtime,reverse=True):
 message=BytesParser(policy=policy.default).parsebytes(path.read_bytes())
 if message['To']=='qa-owner@example.com':
  token=re.search(r'token=([\\w-]+)',message.get_body(preferencelist=('plain',)).get_content()).group(1)
  print(json.dumps({'token':token,'html':bool(message.get_body(preferencelist=('html',))),'subject':str(message['Subject'])}));break
""")
assert mail["html"] and mail["subject"]
call("POST", "/auth/verify-email", json={"token": mail["token"]})
call("POST", "/auth/verify-email", expected=409, json={"token": mail["token"]})
call(
    "POST", "/auth/login", expected=401, json={"email": EMAIL, "password": "IncorrectPassword123!"}
)
profile = call("POST", "/auth/login", json={"email": EMAIL, "password": PASSWORD})
assert profile["role"] == "owner" and call("GET", "/auth/me")["email"] == EMAIL
passed("Account signup, branded verification MIME, one-use verification and cookie login")

contact = call(
    "POST",
    "/leads",
    expected=201,
    json={
        "email": "qa-restaurant@example.com",
        "first_name": "QA",
        "company_name": "QA Restaurant",
        "industry": "Restaurant",
    },
)
call("POST", "/leads", expected=409, json={"email": "QA-RESTAURANT@example.com"})
call("POST", "/leads", expected=422, json={"email": "not-an-email"})
assert call("GET", f"/leads/{contact['id']}")["company_name"] == "QA Restaurant"
passed("Persisted lead creation, validation, duplicate prevention and detail lookup")

conversation = call("POST", "/assistant/conversations", expected=201, json={})
chat_path = f"/assistant/conversations/{conversation['id']}"
payload = {"message": "Show leads", "client_key": str(uuid4())}
reply = call("POST", chat_path + "/messages", json=payload)
assert reply["reply"]["engine"] == "LangGraph · LangChain"
assert any(x["id"] == contact["id"] for x in reply["reply"]["evidence"][0]["records"])
assert call("POST", chat_path + "/messages", json=payload) == reply
assert len(call("GET", chat_path)["turns"]) == 2
passed("LangGraph chat reads actual lead, persists history and deduplicates retries")

campaign = call(
    "POST",
    "/campaigns",
    expected=201,
    json={
        "name": "QA Restaurants Mobile App",
        "audience": "UK restaurants",
        "offer": "Discuss mobile ordering and loyalty options.",
        "lead_ids": [contact["id"]],
    },
)
call("PATCH", f"/campaigns/{campaign['id']}/status", json={"status": "active"})
workflow = call(
    "POST",
    "/workflows",
    expected=202,
    json={"lead_id": contact["id"], "campaign_id": campaign["id"]},
    headers={"Idempotency-Key": str(uuid4())},
)
workflow = wait(f"/workflows/{workflow['id']}", lambda x: x["status"] == "needs_review")
draft = call("GET", f"/emails/{workflow['output']['draft_id']}")
call("POST", f"/emails/{draft['id']}/send", expected=409)
call(
    "POST",
    f"/emails/{draft['id']}/approve",
    json={"expected_revision": draft["revision"], "acknowledge_low_confidence": True},
)
call("POST", f"/emails/{draft['id']}/send", expected=202)
wait(f"/emails/{draft['id']}", lambda x: x["status"] == "sent")
passed("Campaign activation, durable AI workflow, review guard and worker local delivery")

at = (datetime.now(UTC) + timedelta(days=2)).isoformat()
f = call(
    "POST",
    "/followups",
    expected=201,
    json={"lead_id": contact["id"], "campaign_id": campaign["id"], "due_at": at},
)
# Advance this disposable record, not the system clock, then run the actual scheduler twice.
container_python(f"""import asyncio,json
from uuid import UUID
from datetime import timedelta
from app.db.engine import init_db,dispose_db
from app.models.sales import Followup
from app.tasks.worker import sessions,due_followups,now
async def run():
 await init_db()
 async with sessions()() as db:
  row=await db.get(Followup,UUID('{f['id']}'));row.due_at=now()-timedelta(minutes=1);await db.commit()
 await due_followups();await due_followups();await dispose_db()
 print(json.dumps({{'scheduler':'ran_twice'}}))
asyncio.run(run())
""")
f = wait(f"/followups/{f['id']}", lambda x: x["status"] == "ready_for_review")
followdraft = call("GET", f"/emails/{f['draft_id']}")
assert followdraft["status"] == "needs_review"
assert sum(x["id"] == followdraft["id"] for x in call("GET", "/emails")["items"]) == 1
call("POST", f"/emails/{followdraft['id']}/send", expected=409)
call(
    "POST",
    f"/emails/{followdraft['id']}/approve",
    json={"expected_revision": followdraft["revision"], "acknowledge_low_confidence": True},
)
call("POST", f"/emails/{followdraft['id']}/send", expected=202)
wait(f"/emails/{followdraft['id']}", lambda x: x["status"] == "sent")
passed("Due follow-up generates exactly one review draft; approval then worker delivery")

pending = call(
    "POST",
    "/followups",
    expected=201,
    json={"lead_id": contact["id"], "campaign_id": campaign["id"], "due_at": at},
)
body = json.dumps(
    {
        "event_id": str(uuid4()),
        "draft_id": draft["id"],
        "kind": "replied",
        "body": "Interested. Can we discuss a mobile app?",
        "intent": "interested",
    }
).encode()
stamp = str(int(time.time()))
signature = hmac.new(
    b"local-development-webhook-secret", stamp.encode() + b"." + body, hashlib.sha256
).hexdigest()
headers = {
    "Content-Type": "application/json",
    "X-Webhook-Timestamp": stamp,
    "X-Webhook-Signature": signature,
}
call("POST", "/webhooks/email", content=body, headers=headers)
assert call("POST", "/webhooks/email", content=body, headers=headers)["status"] == "duplicate"
assert call("GET", f"/followups/{pending['id']}")["status"] == "cancelled"
assert call("GET", "/inbox")["total"] >= 1
passed("Signed incoming reply, webhook deduplication, inbox and follow-up cancellation")

meeting = call(
    "POST",
    "/meetings",
    expected=201,
    json={
        "lead_id": contact["id"],
        "title": "QA app consultation",
        "start_at": at,
        "timezone": "UTC",
    },
)
wait(f"/meetings/{meeting['id']}", lambda x: x["sync_status"] == "synced")
later = (datetime.now(UTC) + timedelta(days=3)).isoformat()
call(
    "PUT",
    f"/meetings/{meeting['id']}",
    json={
        "lead_id": contact["id"],
        "title": "QA rescheduled consultation",
        "start_at": later,
        "timezone": "UTC",
    },
)
wait(f"/meetings/{meeting['id']}", lambda x: x["sync_status"] == "synced")
call("POST", f"/meetings/{meeting['id']}/cancel")
wait(
    f"/meetings/{meeting['id']}",
    lambda x: x["sync_status"] == "synced" and x["status"] == "cancelled",
)
passed("Meeting booking, rescheduling, cancellation and local calendar worker sync")

# Leave a genuine scheduled follow-up for browser inspection.
ui_lead = call(
    "POST",
    "/leads",
    expected=201,
    json={
        "email": "qa-fitness@example.com",
        "first_name": "Sam",
        "company_name": "QA Fitness Studio",
        "status": "contacted",
        "industry": "Fitness",
    },
)
ui_campaign = call(
    "POST",
    "/campaigns",
    expected=201,
    json={
        "name": "QA Fitness Outreach",
        "audience": "UK fitness studios",
        "offer": "Discuss membership and booking app options.",
        "lead_ids": [ui_lead["id"]],
    },
)
call("PATCH", f"/campaigns/{ui_campaign['id']}/status", json={"status": "active"})
ui_followup = call(
    "POST",
    "/followups",
    expected=201,
    json={"lead_id": ui_lead["id"], "campaign_id": ui_campaign["id"], "due_at": later},
)
call("POST", f"/leads/{contact['id']}/unsubscribe")
call(
    "POST",
    "/meetings",
    expected=409,
    json={"lead_id": contact["id"], "start_at": later, "timezone": "UTC"},
)
call("POST", "/auth/logout")
call("GET", "/auth/me", expected=401)
call("GET", "/leads", expected=401)
passed("Opt-out guard, logout and revoked session")

result = {
    "status": "passed",
    "checks": checks,
    "providers": configuration,
    "ui_lead_id": ui_lead["id"],
    "ui_followup_id": ui_followup["id"],
    "conversation_id": conversation["id"],
}
report = Path("../.local/qa/authenticated-e2e.json")
report.parent.mkdir(parents=True, exist_ok=True)
report.write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps({"status": "passed", "checks": len(checks), "report": str(report)}), flush=True)
