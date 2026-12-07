"""recipient delivery state and business guardrails

Revision ID: 20260927_03
Revises: 20260927_02
"""

import sqlalchemy as sa
from alembic import op

revision = "20260927_03"
down_revision = "20260927_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE clans
        SET settings = jsonb_set(settings, '{minimum_participating_wars}', '3'::jsonb, true)
        WHERE COALESCE((settings->>'minimum_participating_wars')::integer, 3) < 3
        """
    )
    op.create_index(
        "ix_outbox_status_next_attempt",
        "outbox_messages",
        ["status", "next_attempt_at"],
    )
    op.create_table(
        "outbox_deliveries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "outbox_message_id",
            sa.Integer,
            sa.ForeignKey("outbox_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("telegram_chat_id", sa.BigInteger, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.UniqueConstraint("outbox_message_id", "telegram_chat_id", name="uq_outbox_recipient"),
    )
    op.create_index(
        "ix_outbox_deliveries_outbox_message_id",
        "outbox_deliveries",
        ["outbox_message_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_deliveries_outbox_message_id", table_name="outbox_deliveries")
    op.drop_table("outbox_deliveries")
    op.drop_index("ix_outbox_status_next_attempt", table_name="outbox_messages")
