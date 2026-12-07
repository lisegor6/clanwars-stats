"""Repair legacy recipients/states and add dispatch/read-model metadata.

Revision ID: 20260930_06
Revises: 20260928_05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20260930_06"
down_revision = "20260928_05"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "clans", sa.Column("endpoint_health", JSONB(), nullable=False, server_default="{}")
    )
    for table in ("wars", "cwl_wars"):
        op.add_column(table, sa.Column("last_snapshot_at", sa.DateTime(timezone=True)))
    op.add_column("wars", sa.Column("observed_from", sa.String(32)))
    op.add_column("wars", sa.Column("diagnostic", sa.String(256)))
    op.add_column(
        "cwl_wars",
        sa.Column("data_completeness", sa.String(16), nullable=False, server_default="UNKNOWN"),
    )
    op.add_column("cwl_wars", sa.Column("report_error", sa.String(256)))
    op.add_column("cwl_seasons", sa.Column("group_snapshot", JSONB()))
    op.add_column("cwl_seasons", sa.Column("last_group_success_at", sa.DateTime(timezone=True)))
    op.add_column("outbox_deliveries", sa.Column("claim_token", sa.String(36)))
    op.add_column("outbox_deliveries", sa.Column("lease_until", sa.DateTime(timezone=True)))
    # Sent/terminal rows remain immutable history. Identity never implies access.
    repair_sql = """
      UPDATE outbox_deliveries d SET recipient_type='ADMIN_DM', admin_user_id=u.id
      FROM admin_users u WHERE d.telegram_chat_id=u.telegram_user_id
      AND d.status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED');
      UPDATE outbox_deliveries d SET recipient_type='GROUP', admin_user_id=NULL
      FROM outbox_messages m, clans c
      WHERE m.id=d.outbox_message_id AND c.id=m.clan_id
        AND c.notification_chat_id=d.telegram_chat_id AND d.telegram_chat_id<0
        AND d.status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED');
      UPDATE outbox_deliveries d SET recipient_type='UNKNOWN', status='CANCELLED',
        next_attempt_at=NULL, last_error='Legacy recipient provenance unknown.'
      WHERE d.status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED')
      AND NOT (d.recipient_type='ADMIN_DM' AND d.admin_user_id IS NOT NULL)
      AND NOT EXISTS (SELECT 1 FROM outbox_messages m JOIN clans c ON c.id=m.clan_id
        WHERE m.id=d.outbox_message_id AND c.notification_chat_id=d.telegram_chat_id AND d.telegram_chat_id<0);
      UPDATE outbox_deliveries d SET status='CANCELLED',next_attempt_at=NULL,
        last_error='Legacy recipient no longer authorized.'
      FROM outbox_messages m WHERE m.id=d.outbox_message_id
        AND d.recipient_type='ADMIN_DM' AND d.status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED')
        AND NOT EXISTS (SELECT 1 FROM clan_admins ca JOIN admin_users u ON u.id=ca.admin_user_id
          WHERE ca.clan_id=m.clan_id AND ca.admin_user_id=d.admin_user_id AND u.is_active);
      UPDATE outbox_deliveries SET status='FAILED_RETRYABLE', next_attempt_at=now() WHERE status='FAILED';
      UPDATE outbox_messages SET status='FAILED_RETRYABLE', next_attempt_at=now() WHERE status='FAILED';
      UPDATE outbox_deliveries d SET status='EXPIRED', next_attempt_at=NULL,
        last_error='Legacy reminder has no verified expiry window.'
      FROM outbox_messages m WHERE m.id=d.outbox_message_id AND m.kind='WAR_REMINDER'
        AND d.status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED');
      UPDATE outbox_messages SET status='EXPIRED',next_attempt_at=NULL,
        last_error='Legacy reminder has no verified expiry window.'
      WHERE kind='WAR_REMINDER' AND status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED');
      UPDATE notifications n SET status='EXPIRED',error='Legacy reminder expired.'
      WHERE n.status NOT IN ('SENT','DEAD','CANCELLED','EXPIRED') AND EXISTS
        (SELECT 1 FROM outbox_messages m WHERE m.war_id=n.war_id AND m.kind='WAR_REMINDER'
         AND m.payload->>'notification_type'=n.notification_type AND m.status='EXPIRED');
      UPDATE wars SET analytics_settings_snapshot=analytics_settings_snapshot ||
        '{"provenance":"legacy_inferred"}'::jsonb WHERE analytics_settings_snapshot IS NOT NULL;
    """
    for statement in repair_sql.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    for table, names in {
        "clans": ["endpoint_health"],
        "wars": ["last_snapshot_at", "observed_from", "diagnostic"],
        "cwl_wars": ["last_snapshot_at", "data_completeness", "report_error"],
        "cwl_seasons": ["group_snapshot", "last_group_success_at"],
        "outbox_deliveries": ["claim_token", "lease_until"],
    }.items():
        for name in names:
            op.drop_column(table, name)
