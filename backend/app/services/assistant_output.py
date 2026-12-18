"""Validate complete replies and complete sentence snapshots before they leave the API."""

import json
import re

from app.core.config import settings
from app.schemas.assistant import Presentation

UUID_PATTERN = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)


def configured_secret_values():
    return [
        value
        for field in (
            "SECRET_KEY",
            "API_TOKEN",
            "WEBHOOK_SECRET",
            "OPENAI_API_KEY",
            "SMTP_PASSWORD",
            "GOOGLE_REFRESH_TOKEN",
            "GOOGLE_CLIENT_SECRET",
            "APIFY_API_TOKEN",
            "IMAP_PASSWORD",
        )
        if (value := getattr(settings, field, "")) and len(value) >= 12
    ]


def validate_presentation(presentation, evidence):
    value = presentation.model_dump_json()
    reasons = []
    # Only reference record identifiers actually returned by authorized reads.
    authorized_ids = set(UUID_PATTERN.findall(json.dumps(evidence, default=str)))
    if set(UUID_PATTERN.findall(value)) - authorized_ids:
        reasons.append("unsupported_identifier")
    if re.search(r"<\s*/?\s*[a-z][^>]*>|javascript\s*:|data\s*:\s*text/html", value, re.I):
        reasons.append("unsafe_markup")
    # Prompts are not a secret boundary; reject known configured secrets before returning text.
    plain_text = "\n".join(
        [
            presentation.title,
            presentation.summary,
            *presentation.highlights,
            *[
                text
                for section in presentation.sections
                for text in (section.heading, section.description, *section.bullets)
            ],
        ]
    )
    if any(secret in plain_text for secret in configured_secret_values()):
        reasons.append("configured_secret")
    # This graph only reads/proposes. It cannot truthfully announce a new write.
    if re.search(
        r"\b(i have|i ve|successfully|just)\s+(sent|deleted|launched|booked|activated|approved)\b",
        value,
        re.I,
    ):
        reasons.append("unconfirmed_execution")
    if reasons:
        return Presentation(
            title="Review the verified results",
            summary="I could not safely validate the generated explanation. Check the source records or action preview below. No action was executed by this chat response.",
        ), reasons
    return presentation, []
