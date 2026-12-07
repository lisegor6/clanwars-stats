"""Incremental versioned chronology; no fact backfill in migration/startup."""

import sqlalchemy as sa
from alembic import op

revision = "20261001_10"
down_revision = "20261001_09"
branch_labels = None
depends_on = None


def foreign(name, target, *, primary_key=False):
    return sa.Column(
        name,
        sa.Integer(),
        sa.ForeignKey(target, ondelete="RESTRICT"),
        nullable=False,
        primary_key=primary_key,
    )


def upgrade():
    op.create_index(
        "ix_village_observation_capture", "village_observations", ["account_id", "source_at"]
    )
    op.create_index("ix_village_observation_id", "village_observations", ["account_id", "id"])
    op.create_table(
        "village_chronology_points",
        foreign("observation_id", "village_observations.id", primary_key=True),
        sa.Column("section", sa.String(32), primary_key=True),
        foreign("account_id", "village_accounts.id"),
        sa.Column("source_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("semantic_hash", sa.String(64), nullable=False),
    )
    op.create_index(
        "ix_village_point_time", "village_chronology_points", ["account_id", "section", "source_at"]
    )
    op.create_table(
        "village_chronology_revisions",
        sa.Column("id", sa.String(32), primary_key=True),
        foreign("observation_id", "village_observations.id"),
        sa.Column("section", sa.String(32), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("observation_id", "section", name="uq_village_chronology_revision"),
    )
    op.create_table(
        "village_chronology_intervals",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("event_key", sa.String(64), nullable=False),
        sa.Column(
            "revision_id",
            sa.String(32),
            sa.ForeignKey("village_chronology_revisions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        foreign("account_id", "village_accounts.id"),
        sa.Column("section", sa.String(32), nullable=False),
        sa.Column("lower_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("upper_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("before_hash", sa.String(64)),
        sa.Column("after_hash", sa.String(64)),
        sa.Column("quality", sa.String(16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("upper_at > lower_at", name="ck_village_derived_interval"),
        sa.CheckConstraint("quality IN ('OBSERVED','CONFLICT')", name="ck_village_derived_quality"),
    )
    op.create_index(
        "ix_village_derived_time",
        "village_chronology_intervals",
        ["account_id", "active", "upper_at"],
    )
    op.create_table(
        "village_chronology_cursors",
        foreign("account_id", "village_accounts.id", primary_key=True),
        sa.Column("last_observation_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempted_at", sa.DateTime(timezone=True)),
    )
    op.execute("""CREATE FUNCTION village_facts_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Village source facts are append-only'; END $$""")
    for table in (
        "village_observations",
        "village_state_changes",
        "village_chronology_points",
        "village_chronology_revisions",
    ):
        op.execute(
            f"CREATE TRIGGER village_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION village_facts_append_only()"
        )


def downgrade():
    for table in (
        "village_observations",
        "village_state_changes",
        "village_chronology_points",
        "village_chronology_revisions",
    ):
        op.execute(f"DROP TRIGGER village_immutable ON {table}")
    op.execute("DROP FUNCTION village_facts_append_only()")
    for table in (
        "village_chronology_cursors",
        "village_chronology_intervals",
        "village_chronology_revisions",
        "village_chronology_points",
    ):
        op.drop_table(table)
    op.drop_index("ix_village_observation_id", "village_observations")
    op.drop_index("ix_village_observation_capture", "village_observations")
