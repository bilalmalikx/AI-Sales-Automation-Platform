"""Bind newly issued approvals; legacy pending approvals intentionally become invalid."""

import sqlalchemy as sa
from alembic import op

revision = "009_assistant_binding"
down_revision = "008_sales_assistant"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "assistant_conversations",
        sa.Column("authorization_role", sa.String(20), nullable=False, server_default="owner"),
    )
    op.add_column("assistant_actions", sa.Column("approval_digest", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("assistant_conversations", "authorization_role")
    op.drop_column("assistant_actions", "approval_digest")
