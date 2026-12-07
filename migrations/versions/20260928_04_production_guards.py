"""production authorization, health, discovery and delivery guards

Revision ID: 20260928_04
Revises: 20260927_03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260928_04"
down_revision = "20260927_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "admin_users",
        sa.Column("is_global_operator", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.add_column("clans", sa.Column("owner_admin_user_id", sa.Integer))
    op.create_foreign_key(
        "fk_clans_owner_admin_user",
        "clans",
        "admin_users",
        ["owner_admin_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_clans_owner_admin_user_id", "clans", ["owner_admin_user_id"])
    op.execute(
        """
        UPDATE clans AS c
        SET owner_admin_user_id = u.id
        FROM admin_users AS u
        WHERE u.telegram_user_id = NULLIF(c.settings->>'owner_telegram_user_id', '')::bigint
        """
    )
    op.execute(
        """
        UPDATE clans AS c
        SET owner_admin_user_id = owners.admin_user_id
        FROM (
          SELECT clan_id, MIN(admin_user_id) AS admin_user_id
          FROM clan_admins GROUP BY clan_id
        ) AS owners
        WHERE c.id = owners.clan_id AND c.owner_admin_user_id IS NULL
        """
    )
    for name in (
        "last_api_attempt_at",
        "last_normal_success_at",
        "last_cwl_success_at",
        "last_api_error_at",
    ):
        op.add_column("clans", sa.Column(name, sa.DateTime(timezone=True)))
    op.add_column("clans", sa.Column("last_api_error_category", sa.String(64)))
    op.add_column("clans", sa.Column("last_api_error_summary", sa.String(256)))

    op.add_column("wars", sa.Column("analytics_settings_snapshot", postgresql.JSONB()))
    op.add_column(
        "wars", sa.Column("not_in_war_count", sa.Integer, nullable=False, server_default="0")
    )
    op.add_column("wars", sa.Column("last_not_in_war_at", sa.DateTime(timezone=True)))
    op.execute(
        """
        UPDATE wars AS w
        SET analytics_settings_snapshot = jsonb_build_object(
          'bad_attack_percentage_threshold', COALESCE(c.settings->'bad_attack_percentage_threshold', '50'::jsonb),
          'bad_attack_stars_threshold', COALESCE(c.settings->'bad_attack_stars_threshold', '1'::jsonb),
          'bad_attack_operator', COALESCE(c.settings->'bad_attack_operator', '"AND"'::jsonb),
          'settings_version', 1
        )
        FROM clans AS c WHERE c.id = w.clan_id
        """
    )

    op.add_column(
        "outbox_deliveries",
        sa.Column("recipient_type", sa.String(16), nullable=False, server_default="GROUP"),
    )
    op.add_column("outbox_deliveries", sa.Column("admin_user_id", sa.Integer))
    op.create_foreign_key(
        "fk_outbox_delivery_admin",
        "outbox_deliveries",
        "admin_users",
        ["admin_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_outbox_deliveries_admin_user_id", "outbox_deliveries", ["admin_user_id"])
    op.create_index(
        "ix_outbox_delivery_status_due",
        "outbox_deliveries",
        ["status", "next_attempt_at"],
    )
    op.execute(
        """
        UPDATE outbox_deliveries AS d
        SET recipient_type = 'ADMIN_DM', admin_user_id = u.id
        FROM admin_users AS u, outbox_messages AS m, clan_admins AS ca
        WHERE d.outbox_message_id = m.id
          AND u.telegram_user_id = d.telegram_chat_id
          AND ca.clan_id = m.clan_id
          AND ca.admin_user_id = u.id
        """
    )

    op.create_table(
        "cwl_discoveries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("season", sa.String(16), nullable=False),
        sa.Column("war_tag", sa.String(32), nullable=False),
        sa.Column("round_index", sa.Integer, nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="OWN_PENDING"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(256)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.UniqueConstraint("clan_id", "season", "war_tag", name="uq_cwl_discovery"),
    )
    op.create_index("ix_cwl_discovery_due", "cwl_discoveries", ["status", "next_attempt_at"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="SET NULL")),
        sa.Column("actor_telegram_user_id", sa.BigInteger),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_audit_events_clan_id", "audit_events", ["clan_id"])
    op.create_index("ix_audit_events_event_type", "audit_events", ["event_type"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_event_type", table_name="audit_events")
    op.drop_index("ix_audit_events_clan_id", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_cwl_discovery_due", table_name="cwl_discoveries")
    op.drop_table("cwl_discoveries")
    op.drop_index("ix_outbox_delivery_status_due", table_name="outbox_deliveries")
    op.drop_index("ix_outbox_deliveries_admin_user_id", table_name="outbox_deliveries")
    op.drop_constraint("fk_outbox_delivery_admin", "outbox_deliveries", type_="foreignkey")
    op.drop_column("outbox_deliveries", "admin_user_id")
    op.drop_column("outbox_deliveries", "recipient_type")
    op.drop_column("wars", "last_not_in_war_at")
    op.drop_column("wars", "not_in_war_count")
    op.drop_column("wars", "analytics_settings_snapshot")
    for name in (
        "last_api_error_summary",
        "last_api_error_category",
        "last_api_error_at",
        "last_cwl_success_at",
        "last_normal_success_at",
        "last_api_attempt_at",
    ):
        op.drop_column("clans", name)
    op.drop_index("ix_clans_owner_admin_user_id", table_name="clans")
    op.drop_constraint("fk_clans_owner_admin_user", "clans", type_="foreignkey")
    op.drop_column("clans", "owner_admin_user_id")
    op.drop_column("admin_users", "is_global_operator")
