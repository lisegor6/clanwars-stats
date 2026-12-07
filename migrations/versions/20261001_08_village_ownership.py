"""Separate personal ownership foundation; no military data backfill."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261001_08"
down_revision = "20260930_07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "village_users",
        sa.Column("telegram_user_id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("telegram_user_id > 0", name="ck_village_user_id"),
    )
    op.create_table(
        "village_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("player_tag", sa.String(32), nullable=False, unique=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "village_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("village_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "telegram_user_id",
            sa.BigInteger(),
            sa.ForeignKey("village_users.telegram_user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("generation", sa.String(32), nullable=False, unique=True),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("unlinked_at", sa.DateTime(timezone=True)),
        sa.Column("preferences", JSONB(), nullable=False, server_default="{}"),
    )
    op.create_index(
        "uq_village_active_owner",
        "village_links",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("unlinked_at IS NULL"),
    )
    op.create_index("ix_village_links_actor", "village_links", ["telegram_user_id"])
    op.create_table(
        "village_verification_flows",
        sa.Column(
            "telegram_user_id",
            sa.BigInteger(),
            sa.ForeignKey("village_users.telegram_user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("player_tag", sa.String(32), nullable=False),
        sa.Column("nonce", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING','VERIFYING','CANCELLED','DONE')", name="ck_village_flow_status"
        ),
    )
    op.create_table(
        "village_verification_limits",
        sa.Column("bucket", sa.String(80), primary_key=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.CheckConstraint("attempts >= 0", name="ck_village_attempts"),
    )


def downgrade() -> None:
    # Explicit downgrade deletes only new personal tables, including archived links.
    for table in (
        "village_verification_limits",
        "village_verification_flows",
        "village_links",
        "village_accounts",
        "village_users",
    ):
        op.drop_table(table)
