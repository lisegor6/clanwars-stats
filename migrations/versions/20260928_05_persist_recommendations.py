"""persist deterministic recommendation evaluations

Revision ID: 20260928_05
Revises: 20260928_04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260928_05"
down_revision = "20260928_04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recommendations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("player_tag", sa.String(32), nullable=False),
        sa.Column("analysis_key", sa.String(64), nullable=False),
        sa.Column("recommended", sa.Boolean, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("participating_wars", sa.Integer, nullable=False),
        sa.Column("missed_attacks", sa.Integer, nullable=False),
        sa.Column("bad_attacks", sa.Integer, nullable=False),
        sa.Column("combined_issues", sa.Integer, nullable=False),
        sa.Column("considered_war_ids", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.UniqueConstraint("clan_id", "player_tag", "analysis_key", name="uq_recommendation_run"),
    )
    op.create_index("ix_recommendations_clan_player", "recommendations", ["clan_id", "player_tag"])


def downgrade() -> None:
    op.drop_index("ix_recommendations_clan_player", table_name="recommendations")
    op.drop_table("recommendations")
