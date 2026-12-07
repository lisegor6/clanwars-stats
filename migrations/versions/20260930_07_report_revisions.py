"""Immutable report revisions and bounded CWL final reconciliation."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20260930_07"
down_revision = "20260930_06"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cwl_seasons",
        sa.Column("participant_baseline", JSONB(), nullable=False, server_default="{}"),
    )
    op.execute("""UPDATE cwl_seasons s SET participant_baseline=COALESCE((SELECT jsonb_object_agg(
        member->>'tag', jsonb_build_object('name',COALESCE(member->>'name',member->>'tag'),
        'source','LEGACY_GROUP_OBSERVED')) FROM clans c,
        jsonb_array_elements(COALESCE(s.group_snapshot->'clans','[]'::jsonb)) side,
        jsonb_array_elements(COALESCE(side->'members','[]'::jsonb)) member
        WHERE c.id=s.clan_id AND side->>'tag'=c.clan_tag AND member->>'tag' IS NOT NULL),'{}'::jsonb)""")
    for table in ("excel_reports", "cwl_excel_reports"):
        op.add_column(table, sa.Column("source_revision", sa.String(64)))
        op.add_column(
            table, sa.Column("revision_history", JSONB(), nullable=False, server_default="[]")
        )
        op.execute(f"""UPDATE {table} SET revision_history=jsonb_build_array(jsonb_build_object(
            'file_path',file_path,'file_name',file_name,'checksum',checksum,
            'generated_at',generated_at,'source_revision',NULL,'legacy',true))""")
    op.add_column("outbox_deliveries", sa.Column("report_payload", JSONB()))
    op.execute("""UPDATE outbox_deliveries d SET report_payload=m.payload
        FROM outbox_messages m WHERE m.id=d.outbox_message_id AND m.kind='NORMAL_REPORT'
        AND d.status IN ('SENT','SENDING')""")
    # Some legacy parents called a still-pending delivery "partially sent".
    # Reactivate only the parent; never touch SENT/DEAD/CANCELLED/EXPIRED recipients.
    op.execute("""UPDATE outbox_messages m SET status='FAILED_RETRYABLE', next_attempt_at=now()
        WHERE m.status='PARTIALLY_SENT' AND EXISTS (SELECT 1 FROM outbox_deliveries d
        WHERE d.outbox_message_id=m.id AND d.status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED'))""")
    op.add_column("cwl_wars", sa.Column("diagnostic", sa.String(256)))
    op.add_column("cwl_discoveries", sa.Column("last_error_at", sa.DateTime(timezone=True)))
    op.add_column(
        "cwl_discoveries", sa.Column("reconciliation_deadline", sa.DateTime(timezone=True))
    )
    op.add_column(
        "cwl_discoveries",
        sa.Column("reconciliation_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "cwl_discoveries", sa.Column("error_history", JSONB(), nullable=False, server_default="[]")
    )
    op.execute("""UPDATE cwl_discoveries d SET
        status=CASE WHEN w.end_time >= now()-interval '48 hours' THEN 'OWN_RECONCILING' ELSE 'OWN_FINAL_PARTIAL' END,
        next_attempt_at=CASE WHEN w.end_time >= now()-interval '48 hours' THEN now() ELSE NULL END,
        reconciliation_deadline=CASE WHEN w.end_time >= now()-interval '48 hours' THEN now()+interval '24 hours' ELSE now() END,
        last_error='Legacy final report has unverified source revision; history retained.'
        FROM cwl_wars w WHERE w.clan_id=d.clan_id AND w.war_tag=d.war_tag
        AND d.status='OWN_COMPLETE' AND (w.data_completeness<>'COMPLETE' OR NOT EXISTS
        (SELECT 1 FROM cwl_excel_reports r WHERE r.cwl_war_id=w.id AND r.source_revision IS NOT NULL))""")


def downgrade() -> None:
    for table, columns in {
        "cwl_seasons": ["participant_baseline"],
        "excel_reports": ["source_revision", "revision_history"],
        "cwl_excel_reports": ["source_revision", "revision_history"],
        "outbox_deliveries": ["report_payload"],
        "cwl_wars": ["diagnostic"],
        "cwl_discoveries": [
            "last_error_at",
            "reconciliation_deadline",
            "reconciliation_attempts",
            "error_history",
        ],
    }.items():
        for column in columns:
            op.drop_column(table, column)
