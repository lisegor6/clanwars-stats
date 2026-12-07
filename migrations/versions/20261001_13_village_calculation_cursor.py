"""Bounded per-version canonical-history catch-up; raw evidence unchanged."""

import sqlalchemy as sa
from alembic import op

revision = "20261001_13"
down_revision = "20261001_12"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "village_calculation_cursors",
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("village_accounts.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("catalogue_version", sa.String(128), primary_key=True),
        sa.Column("last_observation_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("last_observation_id >= 0", name="ck_village_calculation_cursor"),
    )


def downgrade():
    op.drop_table("village_calculation_cursors")
