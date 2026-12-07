"""Versioned canonical milestone facts and late-observation reconciliation."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261001_12"
down_revision = "20261001_11"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "village_calculation_points",
        sa.Column(
            "observation_id",
            sa.Integer(),
            sa.ForeignKey("village_observations.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("village", sa.String(16), primary_key=True),
        sa.Column("catalogue_version", sa.String(128), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("village_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("semantic_hash", sa.String(64), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.CheckConstraint("village IN ('home','builder')", name="ck_village_calculation_side"),
        sa.CheckConstraint(
            "octet_length(payload::text) <= 2097152", name="ck_village_calculation_size"
        ),
    )
    op.create_index(
        "ix_village_calculation_time",
        "village_calculation_points",
        ["account_id", "catalogue_version", "village", "source_at"],
    )
    op.create_table(
        "village_upgrade_intervals",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("village_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("village", sa.String(16), nullable=False),
        sa.Column("catalogue_version", sa.String(128), nullable=False),
        sa.Column("lower_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("upper_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("before_hash", sa.String(64)),
        sa.Column("after_hash", sa.String(64)),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("quality", sa.String(16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint("village IN ('home','builder')", name="ck_village_upgrade_side"),
        sa.CheckConstraint("lower_at < upper_at", name="ck_village_upgrade_bounds"),
        sa.CheckConstraint("quality IN ('OBSERVED','CONFLICT')", name="ck_village_upgrade_quality"),
        sa.CheckConstraint(
            "octet_length(payload::text) <= 2097152", name="ck_village_upgrade_size"
        ),
    )
    op.create_index(
        "ix_village_upgrade_time",
        "village_upgrade_intervals",
        ["account_id", "catalogue_version", "village", "active", "upper_at"],
    )
    op.execute(
        "CREATE TRIGGER village_immutable BEFORE UPDATE OR DELETE ON village_calculation_points FOR EACH ROW EXECUTE FUNCTION village_facts_append_only()"
    )


def downgrade():
    op.drop_table("village_upgrade_intervals")
    op.drop_table("village_calculation_points")
