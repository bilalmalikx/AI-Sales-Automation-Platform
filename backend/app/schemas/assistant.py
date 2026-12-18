"""Bounded structured presentation and validated assistant tools."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Section(BaseModel):
    heading: str = Field(max_length=140)
    description: str = Field(default="", max_length=4000)
    bullets: list[Annotated[str, Field(max_length=1000)]] = Field(
        default_factory=list, max_length=10
    )


class Presentation(BaseModel):
    title: str = Field(default="Your sales workspace", max_length=160)
    summary: str = Field(default="", max_length=4000)
    highlights: list[Annotated[str, Field(max_length=500)]] = Field(
        default_factory=list, max_length=6
    )
    sections: list[Section] = Field(default_factory=list, max_length=8)


class SendMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=6000)
    client_key: UUID


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["confirm", "cancel"]
    acknowledged: bool = False


class ReadWorkspace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resource: Literal[
        "analytics",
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
        "integrations",
    ]
    query: str = Field(default="", max_length=160)
    identifier: UUID | None = None
    lead_id: UUID | None = None
    campaign_id: UUID | None = None
    intent: str = Field(default="", max_length=40)
    status: str = Field(default="", max_length=40)
    period: Literal["all", "today", "last7days"] = "all"
    metrics: (
        list[Literal["leads", "emails", "inbox", "meetings", "campaigns", "followups"]] | None
    ) = Field(default=None, max_length=6)

    @model_validator(mode="after")
    def supported_filters(self):
        if self.lead_id and self.resource not in {
            "emails",
            "inbox",
            "followups",
            "meetings",
            "workflows",
            "prospects",
        }:
            raise ValueError("Use lead_id only for related records; for leads use identifier")
        if self.campaign_id and self.resource not in {
            "emails",
            "followups",
            "workflows",
            "prospects",
        }:
            raise ValueError("This resource does not support campaign_id filtering")
        if self.intent and self.resource != "inbox":
            raise ValueError("Intent filtering is supported for inbox messages only")
        return self


class ProposeAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[
        "discover_businesses",
        "create_campaign",
        "set_campaign_status",
        "prepare_outreach",
        "edit_draft",
        "approve_email",
        "send_email",
        "reply",
        "schedule_followup",
        "cancel_followup",
        "book_meeting",
        "reschedule_meeting",
        "cancel_meeting",
    ]
    parameters: dict = Field(
        description="Arguments described in the system instructions. Use real record IDs from workspace_data."
    )
