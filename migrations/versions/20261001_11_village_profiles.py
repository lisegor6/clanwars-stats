"""Isolated bounded player profile queue and immutable official-field facts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261001_11"
down_revision = "20261001_10"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "village_profile_facts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("village_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("request_key", sa.String(32), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.UniqueConstraint("account_id", "request_key", name="uq_village_profile_request"),
        sa.CheckConstraint("octet_length(payload::text) <= 262144", name="ck_village_profile_size"),
    )
    op.create_index("ix_village_profile_account", "village_profile_facts", ["account_id", "id"])
    op.create_table(
        "village_profile_states",
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("village_accounts.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "fact_id",
            sa.Integer(),
            sa.ForeignKey("village_profile_facts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "village_profile_jobs",
        sa.Column(
            "link_id",
            sa.Integer(),
            sa.ForeignKey("village_links.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("generation", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("next_due", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("claim_key", sa.String(32)),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(32)),
        sa.CheckConstraint(
            "status IN ('PENDING','RUNNING','IDLE','CANCELLED','DEAD')",
            name="ck_village_profile_job_status",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_village_profile_attempts"),
    )
    op.create_index("ix_village_profile_due", "village_profile_jobs", ["status", "next_due"])
    op.create_table(
        "village_profile_budgets",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("next_allowed", sa.DateTime(timezone=True), nullable=False),
        sa.Column("circuit_until", sa.DateTime(timezone=True)),
    )
    op.execute(
        "INSERT INTO village_profile_budgets(id,next_allowed) VALUES ('player', '1970-01-01T00:00:00Z')"
    )
    op.execute(
        "CREATE TRIGGER village_immutable BEFORE UPDATE OR DELETE ON village_profile_facts FOR EACH ROW EXECUTE FUNCTION village_facts_append_only()"
    )


def downgrade():
    for table in (
        "village_profile_budgets",
        "village_profile_jobs",
        "village_profile_states",
        "village_profile_facts",
    ):
        op.drop_table(table)
