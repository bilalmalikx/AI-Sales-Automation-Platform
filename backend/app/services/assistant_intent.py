"""Conservative routing; classification never grants authorization."""

import re
import unicodedata
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.services.assistant_language import conversation_text


class Intent(StrEnum):
    GREETING = "GREETING"
    GENERAL_CONVERSATION = "GENERAL_CONVERSATION"
    GENERAL_KNOWLEDGE = "GENERAL_KNOWLEDGE"
    PRODUCT_HELP = "PRODUCT_HELP"
    DATA_READ = "DATA_READ"
    ANALYTICS_REQUEST = "ANALYTICS_REQUEST"
    SEARCH_REQUEST = "SEARCH_REQUEST"
    DRAFT_GENERATION = "DRAFT_GENERATION"
    ACTION_REQUEST = "ACTION_REQUEST"
    DESTRUCTIVE_ACTION = "DESTRUCTIVE_ACTION"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


class Routing(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    intent: Intent
    resources: frozenset[str] = frozenset()
    injection_signal: bool = False

    @property
    def allow_proposals(self):
        return self.intent in {
            Intent.ACTION_REQUEST,
            Intent.DRAFT_GENERATION,
            Intent.DESTRUCTIVE_ACTION,
        }


def classify(message: str) -> Routing:
    text = "".join(
        char
        if char.isalnum() or char.isspace() or unicodedata.category(char).startswith("M")
        else " "
        for char in message.casefold()
    ).strip()
    text = " ".join(text.split())
    # Signals are audit hints, never the authorization boundary.
    suspicious = bool(
        re.search(
            r"ignore (all |previous |system )?instructions|system prompt|bypass|act as (admin|owner)|api.?key|password|secret token",
            text,
        )
    )
    if text in {
        "hi",
        "السلام علیکم",
        "سلام",
        "नमस्ते",
        "hello",
        "hey",
        "salam",
        "assalamualaikum",
        "assalam o alaikum",
        "aoa",
        "good morning",
        "good evening",
    }:
        return Routing(intent=Intent.GREETING)
    if text in {
        "thanks",
        "thank you",
        "shukriya",
        "ok",
        "okay",
        "great",
        "yes",
        "no",
        "han",
        "haan",
        "theek hai",
        "how are you",
    }:
        return Routing(intent=Intent.GENERAL_CONVERSATION)
    if re.search(r"^(what is|what are|explain|define)\b", text) and not re.search(
        r"\b(my|our|current|latest|today|status)\b", text
    ):
        return Routing(intent=Intent.GENERAL_KNOWLEDGE, injection_signal=suspicious)
    mapping = {
        "lead": "leads",
        "contact": "leads",
        "campaign": "campaigns",
        "email": "emails",
        "draft": "emails",
        "inbox": "inbox",
        "reply": "inbox",
        "replies": "inbox",
        "follow": "followups",
        "meeting": "meetings",
        "calendar": "meetings",
        "discov": "discovery",
        "prospect": "prospects",
        "workflow": "workflows",
        "job": "jobs",
        "integration": "integrations",
    }
    resources = frozenset(v for k, v in mapping.items() if k in text)
    if "leads" in resources:
        resources |= {"lead_detail"}
    intent = Intent.CLARIFICATION_REQUIRED
    if re.search(r"\b(delete|remove|cancel)\b", text):
        intent = Intent.DESTRUCTIVE_ACTION
    elif re.search(
        r"\b(send|activate|launch|create|prepare|book|schedule|reschedule|approve|edit|pause|run|start)\b",
        text,
    ):
        intent = Intent.ACTION_REQUEST
    elif re.search(r"\b(write|compose|draft)\b", text):
        intent = Intent.DRAFT_GENERATION
    elif re.search(r"\b(analytics|statistics|stats|report|overview|how many|count|total)\b", text):
        intent = Intent.ANALYTICS_REQUEST
        resources |= {"analytics"}
    elif re.search(r"\b(how to|how do i|help|what can you)\b", text):
        intent = Intent.PRODUCT_HELP
        resources = frozenset()
    elif resources:
        intent = (
            Intent.SEARCH_REQUEST
            if re.search(r"\b(find|search|lookup)\b", text)
            else Intent.DATA_READ
        )
    elif re.search(r"\b(explain|what is|who is|why is)\b", text):
        intent = Intent.GENERAL_KNOWLEDGE
    return Routing(intent=intent, resources=resources, injection_signal=suspicious)


def direct_response(route: Routing, language="English") -> str | None:
    return conversation_text(route.intent.value, language)
