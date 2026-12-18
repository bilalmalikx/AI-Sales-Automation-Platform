"""Private chat history, idempotent requests and expiring human confirmations."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Conversation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "assistant_conversations"
    actor: Mapped[str] = mapped_column(String(255), index=True)
    authorization_role: Mapped[str] = mapped_column(String(20), default="owner")
    title: Mapped[str] = mapped_column(String(120), default="New conversation")
    turns: Mapped[list] = mapped_column(JSON, default=list)
    busy_until: Mapped[datetime | None] = mapped_column(DateTime)


class ChatRequest(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "assistant_requests"
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("assistant_conversations.id", ondelete="CASCADE"), index=True
    )
    client_key: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="processing")
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    __table_args__ = (UniqueConstraint("conversation_id", "client_key"),)


class ChatAction(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "assistant_actions"
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("assistant_conversations.id", ondelete="CASCADE"), index=True
    )
    request_id: Mapped[UUID] = mapped_column(
        ForeignKey("assistant_requests.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(40))
    approval_digest: Mapped[str | None] = mapped_column(String(64))
    parameters: Mapped[dict] = mapped_column(JSON)
    preview: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
