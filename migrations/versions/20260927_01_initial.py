"""initial production schema

Revision ID: 20260927_01
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260927_01"
down_revision = None
branch_labels = None
depends_on = None
T = sa.DateTime(timezone=True)
J = postgresql.JSONB(astext_type=sa.Text())


def audit_columns():
    return [
        sa.Column("created_at", T, server_default=sa.text("now()")),
        sa.Column("updated_at", T, server_default=sa.text("now()")),
    ]


def upgrade() -> None:
    op.create_table(
        "clans",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("clan_tag", sa.String(32), nullable=False, unique=True),
        sa.Column("clan_name", sa.String(128), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("settings", J, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("notification_chat_id", sa.BigInteger),
        sa.Column("last_synced_at", T),
        *audit_columns(),
    )
    op.create_table(
        "admin_users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("telegram_user_id", sa.BigInteger, nullable=False, unique=True),
        sa.Column("username", sa.String(64)),
        sa.Column("display_name", sa.String(256)),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        *audit_columns(),
    )
    op.create_table(
        "clan_admins",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "admin_user_id",
            sa.Integer,
            sa.ForeignKey("admin_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint("clan_id", "admin_user_id", name="uq_clan_admin"),
    )
    op.create_table(
        "players",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("player_tag", sa.String(32), nullable=False, unique=True),
        sa.Column("current_name", sa.String(128)),
        *audit_columns(),
    )
    op.create_table(
        "wars",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("external_war_id", sa.String(64), nullable=False),
        sa.Column("clan_tag", sa.String(32), nullable=False),
        sa.Column("clan_name", sa.String(128), nullable=False),
        sa.Column("opponent_tag", sa.String(32), nullable=False),
        sa.Column("opponent_name", sa.String(128), nullable=False),
        sa.Column("team_size", sa.Integer, nullable=False),
        sa.Column("expected_attacks", sa.Integer, nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("preparation_start_time", T),
        sa.Column("start_time", T),
        sa.Column("end_time", T),
        sa.Column("data_completeness", sa.String(16), nullable=False),
        sa.Column("raw_snapshot", J),
        *audit_columns(),
        sa.UniqueConstraint("external_war_id", name="uq_war_identity"),
    )
    op.create_table(
        "war_members",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "war_id", sa.Integer, sa.ForeignKey("wars.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("player_tag", sa.String(32), nullable=False),
        sa.Column("player_name", sa.String(128), nullable=False),
        sa.Column("town_hall", sa.Integer),
        sa.Column("map_position", sa.Integer),
        sa.Column("selected_for_war", sa.Boolean, nullable=False),
        sa.Column("war_preference_at_sync", sa.String(16)),
        *audit_columns(),
        sa.UniqueConstraint("war_id", "player_tag", name="uq_war_member"),
    )
    op.create_table(
        "attacks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "war_id", sa.Integer, sa.ForeignKey("wars.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("attacker_tag", sa.String(32), nullable=False),
        sa.Column("defender_tag", sa.String(32), nullable=False),
        sa.Column("attack_order", sa.Integer, nullable=False),
        sa.Column("attack_timestamp", T),
        sa.Column("stars", sa.Integer, nullable=False),
        sa.Column("destruction_percentage", sa.Float, nullable=False),
        sa.Column("attacker_town_hall", sa.Integer),
        sa.Column("defender_town_hall", sa.Integer),
        sa.Column("raw_attack_data", J, nullable=False),
        *audit_columns(),
        sa.UniqueConstraint("war_id", "attacker_tag", "attack_order", name="uq_normal_attack"),
    )
    op.create_table(
        "player_war_statistics",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "war_id", sa.Integer, sa.ForeignKey("wars.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("player_tag", sa.String(32), nullable=False),
        sa.Column("selected", sa.Boolean, nullable=False),
        sa.Column("actual_attacks", sa.Integer, nullable=False),
        sa.Column("expected_attacks", sa.Integer, nullable=False),
        sa.Column("missed_attacks", sa.Integer, nullable=False),
        sa.Column("bad_attacks", sa.Integer, nullable=False),
        sa.Column("total_stars", sa.Integer, nullable=False),
        sa.Column("average_percentage", sa.Float),
        *audit_columns(),
        sa.UniqueConstraint("war_id", "player_tag", name="uq_player_war_stat"),
    )
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "war_id", sa.Integer, sa.ForeignKey("wars.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("notification_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("sent_at", T),
        sa.Column("error", sa.Text),
        *audit_columns(),
        sa.UniqueConstraint("war_id", "notification_type", name="uq_notification"),
    )
    op.create_table(
        "excel_reports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "war_id", sa.Integer, sa.ForeignKey("wars.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("report_type", sa.String(32), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_path", sa.Text, nullable=False),
        sa.Column("checksum", sa.String(64)),
        sa.Column("generated_at", T),
        sa.Column("delivered_at", T),
        *audit_columns(),
        sa.UniqueConstraint("war_id", "report_type", name="uq_excel_report"),
    )
    op.create_table(
        "api_snapshots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "war_id", sa.Integer, sa.ForeignKey("wars.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("payload", J, nullable=False),
        sa.Column("captured_at", T, server_default=sa.text("now()")),
        sa.UniqueConstraint("war_id", "payload_hash", name="uq_snapshot_hash"),
    )
    op.create_table(
        "cwl_seasons",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("season", sa.String(16), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        *audit_columns(),
        sa.UniqueConstraint("clan_id", "season", name="uq_cwl_season"),
    )
    op.create_table(
        "cwl_wars",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "cwl_season_id",
            sa.Integer,
            sa.ForeignKey("cwl_seasons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("war_tag", sa.String(32), nullable=False),
        sa.Column("round_index", sa.Integer, nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("team_size", sa.Integer, nullable=False),
        sa.Column("start_time", T),
        sa.Column("end_time", T),
        sa.Column("raw_snapshot", J),
        *audit_columns(),
        sa.UniqueConstraint("war_tag", name="uq_cwl_war_tag"),
    )
    op.create_table(
        "cwl_war_members",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "cwl_war_id",
            sa.Integer,
            sa.ForeignKey("cwl_wars.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("player_tag", sa.String(32), nullable=False),
        sa.Column("player_name", sa.String(128), nullable=False),
        sa.Column("town_hall", sa.Integer),
        sa.Column("map_position", sa.Integer),
        *audit_columns(),
        sa.UniqueConstraint("cwl_war_id", "player_tag", name="uq_cwl_war_member"),
    )
    op.create_table(
        "cwl_attacks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "cwl_war_id",
            sa.Integer,
            sa.ForeignKey("cwl_wars.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attacker_tag", sa.String(32), nullable=False),
        sa.Column("defender_tag", sa.String(32), nullable=False),
        sa.Column("attack_order", sa.Integer, nullable=False),
        sa.Column("stars", sa.Integer, nullable=False),
        sa.Column("destruction_percentage", sa.Float, nullable=False),
        sa.Column("attacker_town_hall", sa.Integer),
        sa.Column("defender_town_hall", sa.Integer),
        sa.Column("raw_attack_data", J, nullable=False),
        *audit_columns(),
        sa.UniqueConstraint("cwl_war_id", "attacker_tag", "attack_order", name="uq_cwl_attack"),
    )
    op.create_table(
        "cwl_excel_reports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "cwl_war_id",
            sa.Integer,
            sa.ForeignKey("cwl_wars.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "clan_id", sa.Integer, sa.ForeignKey("clans.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("report_type", sa.String(32), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_path", sa.Text, nullable=False),
        sa.Column("checksum", sa.String(64)),
        sa.Column("generated_at", T),
        sa.Column("delivered_at", T),
        *audit_columns(),
        sa.UniqueConstraint("cwl_war_id", "report_type", name="uq_cwl_excel_report"),
    )
    for table, columns in {
        "clans": ["clan_tag"],
        "wars": ["clan_id", "external_war_id"],
        "war_members": ["war_id", "player_tag"],
        "attacks": ["war_id", "attacker_tag"],
        "player_war_statistics": ["war_id", "player_tag"],
    }.items():
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table in (
        "cwl_excel_reports",
        "cwl_attacks",
        "cwl_war_members",
        "cwl_wars",
        "cwl_seasons",
        "api_snapshots",
        "excel_reports",
        "notifications",
        "player_war_statistics",
        "attacks",
        "war_members",
        "wars",
        "players",
        "clan_admins",
        "admin_users",
        "clans",
    ):
        op.drop_table(table)
