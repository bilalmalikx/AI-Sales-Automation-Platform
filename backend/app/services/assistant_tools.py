"""Bounded workspace reads and human-approved service calls; no raw SQL/shell tools."""

import json
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import func, or_, select

from app.core.config import settings
from app.core.exceptions import ConflictException, ValidationException
from app.models.discovery import DiscoveryRun, Prospect
from app.models.domain import Company, Lead
from app.models.sales import Campaign, EmailDraft, Followup, Job, Meeting, Message, WorkflowRun
from app.repositories.sales import SalesRepository
from app.schemas.assistant import ReadWorkspace
from app.schemas.discovery import DiscoveryInput
from app.schemas.sales import (
    Approval,
    CampaignInput,
    DraftInput,
    FollowupInput,
    Input,
    MeetingInput,
    ReplyInput,
    WorkflowInput,
)
from app.services.sales import SalesService


class Target(Input):
    identifier: UUID


class DraftTarget(Target):
    expected_revision: int = Field(ge=1)


class CampaignChange(Target):
    status: Literal["active", "paused", "draft"]


class EditDraft(DraftInput):
    identifier: UUID


class Reply(ReplyInput):
    lead_id: UUID


class Reschedule(MeetingInput):
    identifier: UUID
    expected_revision: int = Field(ge=1)


class MeetingTarget(DraftTarget):
    pass


class Prepare(Input):
    campaign_id: UUID
    lead_id: UUID | None = None
    prospect_id: UUID | None = None

    @model_validator(mode="after")
    def one_contact(self):
        if bool(self.lead_id) == bool(self.prospect_id):
            raise ValueError("Choose exactly one lead_id or prospect_id")
        return self


ACTION_SCHEMAS = {
    "discover_businesses": DiscoveryInput,
    "create_campaign": CampaignInput,
    "set_campaign_status": CampaignChange,
    "prepare_outreach": Prepare,
    "edit_draft": EditDraft,
    "approve_email": DraftTarget,
    "send_email": DraftTarget,
    "reply": Reply,
    "schedule_followup": FollowupInput,
    "cancel_followup": Target,
    "book_meeting": MeetingInput,
    "reschedule_meeting": Reschedule,
    "cancel_meeting": MeetingTarget,
}
ROUTES = {
    "discover_businesses": "discovery",
    "create_campaign": "campaigns",
    "set_campaign_status": "campaigns",
    "prepare_outreach": "workflow",
    "edit_draft": "emails",
    "approve_email": "emails",
    "send_email": "emails",
    "reply": "inbox",
    "schedule_followup": "followups",
    "cancel_followup": "followups",
    "book_meeting": "meetings",
    "reschedule_meeting": "meetings",
    "cancel_meeting": "meetings",
}


def serial(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC).isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {k: serial(v) for k, v in value.items()}
    if isinstance(value, list):
        return [serial(v) for v in value]
    return value


def card(obj, title, route, **fields):
    return {
        "id": str(obj.id),
        "title": str(title)[:300],
        "route": route,
        "fields": [
            {"label": k.replace("_", " ").title(), "value": str(serial(v))[:6000]}
            for k, v in fields.items()
            if v is not None
        ],
    }


async def read_workspace(db, value: ReadWorkspace):
    """Live, bounded database facts. Website and inbox text are untrusted data."""
    if value.resource == "analytics":
        from zoneinfo import ZoneInfo

        prefs = await SalesRepository(db).settings()
        start = None
        if value.period != "all":
            local = datetime.now(ZoneInfo(prefs.timezone)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            if value.period == "last7days":
                local -= timedelta(days=6)
            start = local.astimezone(UTC).replace(tzinfo=None)
        metrics = []
        for resource, label, model, column, conditions in [
            ("leads", "Leads created", Lead, Lead.created_at, []),
            (
                "emails",
                "Emails sent",
                EmailDraft,
                EmailDraft.sent_at,
                [EmailDraft.status == "sent"],
            ),
            (
                "inbox",
                "Replies received",
                Message,
                Message.created_at,
                [Message.direction == "incoming"],
            ),
            ("meetings", "Meetings created", Meeting, Meeting.created_at, []),
            ("campaigns", "Campaigns created", Campaign, Campaign.created_at, []),
            ("followups", "Follow-ups created", Followup, Followup.created_at, []),
        ]:
            selected = (
                value.metrics
                if value.metrics is not None
                else ["leads", "emails", "inbox", "meetings"]
            )
            if resource not in selected:
                continue
            count = await db.scalar(
                select(func.count())
                .select_from(model)
                .where(*conditions, *([column >= start] if start else []))
            )
            metrics.append({"label": label, "value": str(count)})
        return {
            "title": "Workspace report",
            "period": value.period,
            "timezone": prefs.timezone,
            "metrics": metrics,
            "records": [],
        }
    if value.resource == "integrations":
        return {
            "title": "Configured connections",
            "records": [],
            "metrics": [
                {"label": "Email provider", "value": settings.EMAIL_PROVIDER},
                {"label": "Calendar provider", "value": settings.CALENDAR_PROVIDER},
                {"label": "Inbox enabled", "value": str(settings.IMAP_ENABLED)},
                {"label": "Live delivery enabled", "value": str(settings.LIVE_DELIVERY_ENABLED)},
            ],
            "note": "Configuration is not a live connectivity test. Calendar/token failures appear in meeting and job results.",
        }
    if value.resource in {"leads", "lead_detail"}:
        stmt = select(Lead).join(Company, Lead.company_id == Company.id)
        if value.identifier:
            stmt = stmt.where(Lead.id == value.identifier)
        if value.query:
            pattern = "%" + value.query + "%"
            stmt = stmt.where(
                or_(
                    Company.name.ilike(pattern),
                    Company.city.ilike(pattern),
                    Company.industry.ilike(pattern),
                    Lead.email.ilike(pattern),
                    Lead.first_name.ilike(pattern),
                )
            )
        if value.status:
            stmt = stmt.where(Lead.status == value.status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        leads = (await db.scalars(stmt.order_by(Lead.created_at.desc()).limit(10))).all()
        records = [
            card(
                x,
                x.company.name,
                "leads",
                email=x.email,
                status=x.status,
                industry=x.company.industry,
                city=x.company.city,
                website=x.company.website,
                **(
                    {"evidence": json.dumps(x.research or {}, default=str)[:6000]}
                    if value.resource == "lead_detail"
                    else {}
                ),
            )
            for x in leads
        ]
        return {
            "title": "Lead research" if value.resource == "lead_detail" else "Matching leads",
            "total": total,
            "records": records,
            "note": "Showing at most 10 matches. App-not-found or uncertain evidence does not prove that a business has no app or wants one.",
        }
    models = {
        "campaigns": Campaign,
        "emails": EmailDraft,
        "inbox": Message,
        "followups": Followup,
        "meetings": Meeting,
        "discovery": DiscoveryRun,
        "prospects": Prospect,
        "workflows": WorkflowRun,
        "jobs": Job,
    }
    model = models[value.resource]
    stmt = select(model)
    for field in ("lead_id", "campaign_id"):
        selected = getattr(value, field)
        if selected is not None:
            column = getattr(model, field, None)
            if column is None:
                raise ValidationException(f"{value.resource} does not support {field} filtering")
            stmt = stmt.where(column == selected)
    if value.intent:
        if model is not Message:
            raise ValidationException("Intent filtering is supported for inbox messages only")
        stmt = stmt.where(Message.intent == value.intent)
    if value.identifier:
        stmt = (
            stmt.where(Prospect.run_id == value.identifier)
            if model is Prospect
            else stmt.where(model.id == value.identifier)
        )
    if value.status:
        stmt = stmt.where(model.status == value.status)
    if value.query:
        column = {
            Campaign: Campaign.name,
            EmailDraft: EmailDraft.subject,
            Message: Message.body,
            Prospect: Prospect.company,
        }.get(model)
        if column is not None:
            stmt = stmt.where(column.ilike("%" + value.query + "%"))
    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (await db.scalars(stmt.order_by(model.created_at.desc()).limit(10))).all()
    records = []
    for x in rows:
        if model is Campaign:
            records.append(
                card(
                    x,
                    x.name,
                    "campaigns",
                    audience=x.audience,
                    offer=x.offer,
                    status=x.status,
                    lead_ids=[
                        str(v) for v in (await SalesService(db).campaign_response(x)).lead_ids
                    ],
                )
            )
        elif model is EmailDraft:
            lead = await SalesRepository(db).get(Lead, x.lead_id)
            records.append(
                card(
                    x,
                    x.subject,
                    "emails",
                    recipient=lead.email,
                    status=x.status,
                    revision=x.revision,
                    body=x.body[:6000],
                    failure=x.failure,
                )
            )
        elif model is Message:
            records.append(
                card(
                    x,
                    x.subject or "Conversation",
                    "inbox",
                    lead_id=x.lead_id,
                    direction=x.direction,
                    intent=x.intent,
                    body=x.body[:2000],
                    status=x.status,
                )
            )
        elif model is Followup:
            records.append(
                card(
                    x,
                    "Follow-up",
                    "followups",
                    lead_id=x.lead_id,
                    campaign_id=x.campaign_id,
                    due_at=x.due_at,
                    status=x.status,
                    draft_id=x.draft_id,
                )
            )
        elif model is Meeting:
            records.append(
                card(
                    x,
                    x.title,
                    "meetings",
                    lead_id=x.lead_id,
                    start_at=x.start_at,
                    end_at=x.end_at,
                    timezone=x.timezone,
                    status=x.status,
                    sync_status=x.sync_status,
                    revision=x.revision,
                    error=x.error,
                )
            )
        elif model is DiscoveryRun:
            records.append(
                card(
                    x,
                    "Business discovery",
                    "discovery",
                    parameters=x.parameters,
                    status=x.status,
                    stage=x.stage,
                    total=x.total,
                    processed=x.processed,
                    error=x.error,
                )
            )
        elif model is Prospect:
            records.append(
                card(
                    x,
                    x.company,
                    "discovery",
                    website=x.website,
                    emails=x.emails,
                    app_status=x.app_status,
                    status=x.status,
                    reason=x.reason,
                    lead_id=x.lead_id,
                )
            )
        elif model is WorkflowRun:
            records.append(
                card(
                    x,
                    "Outreach workflow",
                    "workflow",
                    lead_id=x.lead_id,
                    campaign_id=x.campaign_id,
                    status=x.status,
                    stage=x.stage,
                    output=x.output,
                    error=x.error,
                )
            )
        else:
            records.append(
                card(
                    x, x.kind, "overview", status=x.status, resource_id=x.resource_id, error=x.error
                )
            )
    return {
        "title": value.resource.replace("_", " ").title(),
        "total": total,
        "records": records,
        "note": "Showing at most 10 records. Queued work has not yet completed; SMTP acceptance does not prove inbox delivery.",
    }


async def preview_action(db, kind, parameters):
    schema = ACTION_SCHEMAS[kind]
    value = schema.model_validate(parameters)
    args = serial(value.model_dump())
    repo = SalesRepository(db)
    details = [
        {"label": k.replace("_", " ").title(), "value": str(v)}
        for k, v in args.items()
        if v is not None
    ]
    warning = "Confirm to apply this change. No action has executed yet."
    if kind in {"approve_email", "send_email", "edit_draft"}:
        draft = await repo.get(EmailDraft, value.identifier)
        if draft.revision != value.expected_revision:
            raise ConflictException(
                "Draft changed. Read its current revision before proposing an action."
            )
        if kind == "send_email" and (
            draft.status != "approved" or draft.approved_revision != draft.revision
        ):
            raise ConflictException(
                "Review and approve the current email first. Sending is a separate confirmation."
            )
        lead = await repo.get(Lead, draft.lead_id)
        details = [
            {"label": "Recipient", "value": lead.email or ""},
            {"label": "Subject", "value": getattr(value, "subject", draft.subject)},
            {"label": "Email body", "value": getattr(value, "body", draft.body)},
            {"label": "Revision", "value": str(draft.revision)},
        ]
        warning = "Review the complete recipient, subject and body. Approval acknowledges unverified research; sending requires a separate confirmation."
    if kind == "create_campaign":
        if len(value.lead_ids) > 20:
            raise ValidationException("Choose at most 20 contacts per assistant campaign preview.")
        for lead_id in value.lead_ids:
            lead = await repo.get(Lead, lead_id)
            if lead.status == "unsubscribed":
                raise ValidationException("Unsubscribed contacts cannot be selected.")
            details.append(
                {
                    "label": "Selected contact",
                    "value": f'{lead.company.name} · {lead.email or "No email"}',
                }
            )
    if kind == "set_campaign_status":
        campaign = await repo.get(Campaign, value.identifier)
        details.insert(0, {"label": "Campaign", "value": campaign.name})
    if kind == "cancel_followup":
        followup = await repo.get(Followup, value.identifier)
        lead = await repo.get(Lead, followup.lead_id)
        details.extend(
            [
                {"label": "Contact", "value": lead.email or ""},
                {"label": "Due at (UTC)", "value": serial(followup.due_at)},
            ]
        )
    if kind == "discover_businesses":
        if value.mode != "fresh":
            raise ValidationException(
                "Assistant discovery supports fresh searches only. Choose fresh mode."
            )
        warning = f"This may use paid Apify/AI credits. Backend daily/monthly limits apply; provider cap is ${settings.DISCOVERY_RUN_BUDGET_USD} per run. No automatic email sends."
    if kind in {
        "prepare_outreach",
        "schedule_followup",
        "book_meeting",
        "reschedule_meeting",
        "reply",
    }:
        if getattr(value, "lead_id", None):
            lead = await repo.get(Lead, value.lead_id)
            details.insert(
                0,
                {"label": "Contact", "value": f'{lead.company.name} · {lead.email or "No email"}'},
            )
        if getattr(value, "campaign_id", None):
            campaign = await repo.get(Campaign, value.campaign_id)
            details.insert(0, {"label": "Campaign", "value": campaign.name})
        if getattr(value, "prospect_id", None):
            prospect = await repo.get(Prospect, value.prospect_id)
            details.insert(
                0,
                {
                    "label": "Business / public emails",
                    "value": f"{prospect.company} · {prospect.emails}",
                },
            )
    if kind in {"book_meeting", "reschedule_meeting", "cancel_meeting"}:
        warning = "Confirm only after agreeing the time with the contact. Calendar sync may send an external invitation/update. Check sync status for actual success."
        if kind != "book_meeting":
            meeting = await repo.get(Meeting, value.identifier)
            if meeting.revision != value.expected_revision:
                raise ConflictException("Meeting changed. Read its latest revision first.")
            if kind == "cancel_meeting":
                lead = await repo.get(Lead, meeting.lead_id)
                details = [
                    {"label": "Contact", "value": lead.email or ""},
                    {"label": "Meeting", "value": meeting.title},
                    {"label": "Start (UTC)", "value": serial(meeting.start_at)},
                ]
    preview = {
        "title": kind.replace("_", " ").title(),
        "description": warning,
        "fields": details,
        "route": ROUTES[kind],
    }
    if kind == "discover_businesses":
        preview["cost_cap"] = settings.DISCOVERY_RUN_BUDGET_USD
    if kind == "reply":
        preview["description"] = (
            "Save this reply as a draft. Sending requires a separate preview and confirmation."
        )
    return args, preview


async def execute_action(db, action):
    """Only the confirmation endpoint calls this. Existing service guards remain authoritative."""
    kind, p = action.kind, action.parameters
    value = ACTION_SCHEMAS[kind].model_validate(p)
    service = SalesService(db)
    await service.repo.settings(lock=True)
    if kind in {"approve_email", "send_email", "edit_draft"}:
        draft = await service.repo.get(EmailDraft, value.identifier, lock=True)
        if draft.revision != value.expected_revision:
            raise ConflictException("Draft changed after preview. Request a new preview.")
        lead = await service.repo.get(Lead, draft.lead_id, lock=True)
        reviewed_recipient = next(
            (
                field["value"]
                for field in action.preview.get("fields", [])
                if field["label"] == "Recipient"
            ),
            None,
        )
        if reviewed_recipient != (lead.email or ""):
            raise ConflictException(
                "Recipient changed after preview. Review a fresh preview before continuing."
            )
    if kind in {"reschedule_meeting", "cancel_meeting"}:
        meeting = await service.repo.get(Meeting, value.identifier, lock=True)
        if meeting.revision != value.expected_revision:
            raise ConflictException("Meeting changed after preview. Request a new preview.")
    if kind == "discover_businesses":
        from app.services.discovery import start

        if action.preview.get("cost_cap") != settings.DISCOVERY_RUN_BUDGET_USD:
            raise ConflictException("Discovery charge cap changed. Request a new preview.")
        obj = await start(db, value, "assistant:" + str(action.id))
    elif kind == "create_campaign":
        obj = await service.save_campaign(value)
    elif kind == "set_campaign_status":
        obj = await service.campaign_status(value.identifier, value.status)
    elif kind == "prepare_outreach":
        if value.prospect_id:
            from app.services.discovery import prepare_outreach

            obj = await prepare_outreach(
                db, value.prospect_id, value.campaign_id, "assistant:" + str(action.id)
            )
        else:
            obj = await service.start_workflow(
                WorkflowInput(lead_id=value.lead_id, campaign_id=value.campaign_id),
                "assistant:" + str(action.id),
            )
    elif kind == "edit_draft":
        obj = await service.edit_draft(
            value.identifier, DraftInput.model_validate(value.model_dump(exclude={"identifier"}))
        )
    elif kind == "approve_email":
        obj = await service.approve(
            value.identifier,
            Approval(expected_revision=value.expected_revision, acknowledge_low_confidence=True),
        )
    elif kind == "send_email":
        obj = await service.send(value.identifier)
    elif kind == "reply":
        obj = await service.reply(value.lead_id, ReplyInput(body=value.body, subject=value.subject))
    elif kind == "schedule_followup":
        obj = await service.schedule(value)
    elif kind == "cancel_followup":
        obj = await service.cancel_followup(value.identifier)
    elif kind == "book_meeting":
        obj = await service.book(value)
    elif kind == "reschedule_meeting":
        obj = await service.book(
            MeetingInput.model_validate(
                {k: v for k, v in p.items() if k not in {"identifier", "expected_revision"}}
            ),
            value.identifier,
        )
    elif kind == "cancel_meeting":
        obj = await service.cancel_meeting(value.identifier)
    else:
        raise ValidationException("Unsupported action")
    return {
        "id": str(obj.id),
        "status": getattr(obj, "status", "saved"),
        "route": ROUTES[kind],
        "description": "Saved by the backend. Queued jobs run separately; check their live status before treating delivery or calendar sync as complete.",
    }
