"""Incremental JSON answer extraction. Raw model tokens and tool arguments never leave here."""

import json
import re
from contextlib import aclosing
from contextvars import ContextVar

from app.schemas.assistant import Presentation
from app.services.assistant_output import configured_secret_values, validate_presentation

runtime_context = ContextVar("assistant_runtime_context", default=None)


def string_field(buffer, name):
    match = re.search(r'"' + re.escape(name) + r'"\s*:\s*(")', buffer)
    if not match:
        return "", False
    value = buffer[match.start(1) :]
    try:
        parsed, _ = json.JSONDecoder().raw_decode(value)
        return parsed if isinstance(parsed, str) else "", True
    except ValueError:
        try:
            return json.loads(value + '"'), False
        except ValueError:
            return "", False


class AnswerStream:
    def __init__(self, context, planner=False):
        self.context = context
        self.planner = planner
        self.buffer = ""
        self.last = None
        self.blocked = False

    async def feed(self, text):
        self.buffer += text
        if len(self.buffer) > 64000:
            raise ValueError("Model response exceeds streaming limit")
        if not self.context or not self.context.get("emit") or self.blocked:
            return
        if self.planner and string_field(self.buffer, "step")[0] != "answer":
            return
        title, title_complete = string_field(self.buffer, "title")
        summary, summary_complete = string_field(self.buffer, "summary")
        if not summary_complete:
            # Hold incomplete sentences, escapes, UUIDs and credentials for validation.
            boundaries = list(re.finditer(r"[.!?]\s+|[。؟\u06d4\n]", summary))
            summary = summary[: boundaries[-1].end()] if boundaries else ""
        if not summary_complete and any(
            summary.endswith(secret[:length])
            for secret in configured_secret_values()
            for length in range(4, len(secret))
        ):
            return  # A credential may span a sentence/chunk boundary; wait before releasing it.
        if not title_complete:
            title = ""
        if not title and not summary:
            return
        candidate = Presentation(title=title or "Your sales assistant", summary=summary)
        safe, flags = validate_presentation(candidate, self.context["evidence"])
        if flags:
            self.blocked = True
            await self.context["emit"]("reset", {})
            return
        snapshot = {"title": safe.title, "summary": safe.summary}
        if snapshot != self.last:
            await self.context["emit"]("presentation", snapshot)
            self.last = snapshot


async def stream_model(model, messages, *, planner=False):
    context = runtime_context.get()
    if not context or not context.get("emit"):
        return await model.ainvoke(messages)
    answer = AnswerStream(context, planner=planner)
    result = None
    async with aclosing(model.astream(messages)) as chunks:
        async for chunk in chunks:
            result = chunk if result is None else result + chunk
            if isinstance(chunk.content, str):
                await answer.feed(chunk.content)
    if result is None:
        raise ValueError("Empty model response")
    # LangChain assembles native tool-call chunks and usage metadata here.
    from langchain_core.messages import message_chunk_to_message

    return message_chunk_to_message(result)
