"""Owner-gated persistent import and immutable observation intervals."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261001_09"
down_revision = "20261001_08"
branch_labels = None
depends_on = None


def fk(name, target, *, primary_key=False, nullable=False):
    return sa.Column(
        name,
        sa.Integer(),
        sa.ForeignKey(target, ondelete="RESTRICT"),
        primary_key=primary_key,
        nullable=nullable,
    )


def date(name, *, nullable=False):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade():
    op.create_table(
        "village_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        fk("account_id", "village_accounts.id"),
        sa.Column("import_key", sa.String(64), nullable=False),
        sa.Column("raw_hash", sa.String(64), nullable=False),
        sa.Column("gameplay_hash", sa.String(64), nullable=False),
        date("source_at", nullable=True),
        date("received_at"),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.UniqueConstraint("account_id", "import_key", name="uq_village_observation_import"),
        sa.CheckConstraint(
            "octet_length(payload::text) <= 2097152", name="ck_village_observation_size"
        ),
    )
    op.create_index(
        "ix_village_observation_account", "village_observations", ["account_id", "received_at"]
    )
    op.create_table(
        "village_import_previews",
        sa.Column("nonce", sa.String(32), primary_key=True),
        fk("link_id", "village_links.id"),
        sa.Column("generation", sa.String(32), nullable=False),
        date("created_at"),
        date("expires_at"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("raw_hash", sa.String(64), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        fk("observation_id", "village_observations.id", nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING','CANCELLED','DONE')", name="ck_village_preview_status"
        ),
        sa.CheckConstraint(
            "octet_length(payload::text) <= 2097152", name="ck_village_preview_size"
        ),
    )
    op.create_index("ix_village_preview_expiry", "village_import_previews", ["expires_at"])
    op.create_table(
        "village_section_states",
        fk("account_id", "village_accounts.id", primary_key=True),
        sa.Column("section", sa.String(32), primary_key=True),
        fk("observation_id", "village_observations.id"),
        date("source_at"),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("records", JSONB(), nullable=False),
        sa.CheckConstraint("revision > 0", name="ck_village_state_revision"),
    )
    op.create_table(
        "village_state_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        fk("account_id", "village_accounts.id"),
        fk("observation_id", "village_observations.id"),
        sa.Column("section", sa.String(32), nullable=False),
        date("lower_at"),
        date("upper_at"),
        sa.Column("before", JSONB(), nullable=False),
        sa.Column("after", JSONB(), nullable=False),
        sa.UniqueConstraint("observation_id", "section", name="uq_village_state_change"),
        sa.CheckConstraint("upper_at > lower_at", name="ck_village_change_interval"),
    )
    op.create_index(
        "ix_village_change_account", "village_state_changes", ["account_id", "upper_at"]
    )


def downgrade():
    for table in (
        "village_state_changes",
        "village_section_states",
        "village_import_previews",
        "village_observations",
    ):
        op.drop_table(table)
