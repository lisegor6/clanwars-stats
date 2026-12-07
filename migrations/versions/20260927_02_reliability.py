"""reliability lifecycle and transactional outbox

Revision ID: 20260927_02
Revises: 20260927_01
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260927_02"
down_revision = "20260927_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("wars", sa.Column("observed_at", sa.DateTime(timezone=True)))
    op.add_column("wars", sa.Column("finalized_at", sa.DateTime(timezone=True)))
    op.add_column("wars", sa.Column("abandoned_at", sa.DateTime(timezone=True)))
    op.add_column("wars", sa.Column("last_remaining_seconds", sa.Integer))
    op.create_table(
        "outbox_messages",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("war_id", sa.Integer, sa.ForeignKey("wars.id", ondelete="CASCADE")),
        sa.Column(
            "excel_report_id", sa.Integer, sa.ForeignKey("excel_reports.id", ondelete="CASCADE")
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.UniqueConstraint("idempotency_key", name="uq_outbox_idempotency"),
    )
    op.create_index("ix_outbox_messages_clan_id", "outbox_messages", ["clan_id"])
    op.create_index("ix_outbox_messages_war_id", "outbox_messages", ["war_id"])
    op.drop_constraint("uq_cwl_war_tag", "cwl_wars", type_="unique")
    op.create_unique_constraint("uq_cwl_war_perspective", "cwl_wars", ["clan_id", "war_tag"])


def downgrade() -> None:
    op.drop_constraint("uq_cwl_war_perspective", "cwl_wars", type_="unique")
    op.create_unique_constraint("uq_cwl_war_tag", "cwl_wars", ["war_tag"])
    op.drop_index("ix_outbox_messages_war_id", table_name="outbox_messages")
    op.drop_index("ix_outbox_messages_clan_id", table_name="outbox_messages")
    op.drop_table("outbox_messages")
    op.drop_column("wars", "abandoned_at")
    op.drop_column("wars", "last_remaining_seconds")
    op.drop_column("wars", "finalized_at")
    op.drop_column("wars", "observed_at")
