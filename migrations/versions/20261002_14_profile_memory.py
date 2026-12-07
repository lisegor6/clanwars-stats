"""Preserve versioned API memory through partial responses; raw facts unchanged."""

import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261002_14"
down_revision = "20261001_13"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "village_profile_history_points",
        sa.Column(
            "fact_id",
            sa.Integer(),
            sa.ForeignKey("village_profile_facts.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("progress", JSONB(), nullable=False),
    )
    op.create_table(
        "village_profile_memories",
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("village_accounts.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("catalogue_version", sa.String(128), primary_key=True),
        sa.Column("progress", JSONB(), nullable=False),
    )
    connection = op.get_bind()
    # Stream once during stopped-writer migration; never scan history on poll.
    # Freeze the reconstruction here rather than importing mutable app code.
    rows = connection.execution_options(stream_results=True).execute(
        sa.text(
            "SELECT id, account_id, payload->'_canonical_progress' AS progress "
            "FROM village_profile_facts WHERE payload ? '_canonical_progress' "
            "ORDER BY received_at,id"
        )
    )
    # SQLAlchemy applies execution options to the connection. Keep this read
    # cursor streaming, but restore normal rowcounts for writes/Alembic itself.
    connection.execution_options(stream_results=False)
    for row in rows:
        current = row.progress
        version = current["catalogue"]
        if type(version) is not str or not 1 <= len(version) <= 128:
            raise ValueError("Invalid archived API catalogue version")
        previous = connection.execute(
            sa.text(
                "SELECT progress FROM village_profile_memories WHERE account_id=:account AND catalogue_version=:version"
            ),
            {"account": row.account_id, "version": version},
        ).scalar_one_or_none()
        memory = dict(previous.get("memory", {})) if previous else {}
        for village, state in current["villages"].items():
            if village not in {"home", "builder"}:
                raise ValueError("Invalid archived API village")
            highest = dict(memory.get(village, []))
            # Actual completed counters are the evidence. A defective old
            # highest is not evidence for adding or retracting observations.
            for key, count in state["completed"]:
                if type(key) is not str or type(count) is not int or not 0 <= count <= 1:
                    raise ValueError("Invalid archived API milestone")
                highest[key] = max(highest.get(key, 0), count)
            if len(highest) > 16384:
                raise ValueError("Oversized archived API memory")
            state["highest"] = sorted([key, count] for key, count in highest.items())
            memory[village] = state["highest"]
        current["memory"] = memory
        encoded = json.dumps(current)
        connection.execute(
            sa.text(
                "INSERT INTO village_profile_history_points(fact_id,progress) VALUES(:id,CAST(:progress AS jsonb))"
            ),
            {"progress": encoded, "id": row.id},
        )
        connection.execute(
            sa.text(
                "INSERT INTO village_profile_memories(account_id,catalogue_version,progress) "
                "VALUES(:account,:version,CAST(:progress AS jsonb)) "
                "ON CONFLICT(account_id,catalogue_version) DO UPDATE SET progress=excluded.progress"
            ),
            {"account": row.account_id, "version": version, "progress": encoded},
        )


def downgrade():
    op.drop_table("village_profile_memories")
    op.drop_table("village_profile_history_points")
