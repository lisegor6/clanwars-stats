from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )


class Clan(Timestamped, Base):
    __tablename__ = "clans"
    __table_args__ = (Index("ix_clans_clan_tag", "clan_tag"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_tag: Mapped[str] = mapped_column(String(32), unique=True)
    clan_name: Mapped[str] = mapped_column(String(128))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    owner_admin_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="RESTRICT"), index=True
    )
    notification_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_api_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_normal_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_cwl_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_api_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_api_error_category: Mapped[str | None] = mapped_column(String(64))
    last_api_error_summary: Mapped[str | None] = mapped_column(String(256))
    endpoint_health: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )


class AdminUser(Timestamped, Base):
    __tablename__ = "admin_users"
    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    username: Mapped[str | None] = mapped_column(String(64))
    display_name: Mapped[str | None] = mapped_column(String(256))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_global_operator: Mapped[bool] = mapped_column(Boolean, default=False)


class ClanAdmin(Base):
    __tablename__ = "clan_admins"
    __table_args__ = (UniqueConstraint("clan_id", "admin_user_id", name="uq_clan_admin"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"))
    admin_user_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id", ondelete="CASCADE"))


class Player(Timestamped, Base):
    __tablename__ = "players"
    id: Mapped[int] = mapped_column(primary_key=True)
    player_tag: Mapped[str] = mapped_column(String(32), unique=True)
    current_name: Mapped[str | None] = mapped_column(String(128))


class War(Timestamped, Base):
    __tablename__ = "wars"
    __table_args__ = (UniqueConstraint("external_war_id", name="uq_war_identity"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"), index=True)
    external_war_id: Mapped[str] = mapped_column(String(64), index=True)
    clan_tag: Mapped[str] = mapped_column(String(32))
    clan_name: Mapped[str] = mapped_column(String(128))
    opponent_tag: Mapped[str] = mapped_column(String(32))
    opponent_name: Mapped[str] = mapped_column(String(128))
    team_size: Mapped[int] = mapped_column(Integer)
    expected_attacks: Mapped[int] = mapped_column(Integer, default=2)
    state: Mapped[str] = mapped_column(String(32))
    preparation_start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_completeness: Mapped[str] = mapped_column(String(16), default="UNKNOWN")
    raw_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    abandoned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_remaining_seconds: Mapped[int | None] = mapped_column(Integer)
    analytics_settings_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    not_in_war_count: Mapped[int] = mapped_column(Integer, default=0)
    last_not_in_war_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_from: Mapped[str | None] = mapped_column(String(32))
    diagnostic: Mapped[str | None] = mapped_column(String(256))


class WarMember(Timestamped, Base):
    __tablename__ = "war_members"
    __table_args__ = (UniqueConstraint("war_id", "player_tag", name="uq_war_member"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"), index=True)
    player_tag: Mapped[str] = mapped_column(String(32), index=True)
    player_name: Mapped[str] = mapped_column(String(128))
    town_hall: Mapped[int | None] = mapped_column(Integer)
    map_position: Mapped[int | None] = mapped_column(Integer)
    selected_for_war: Mapped[bool] = mapped_column(Boolean, default=True)
    war_preference_at_sync: Mapped[str | None] = mapped_column(String(16))


class Attack(Timestamped, Base):
    __tablename__ = "attacks"
    __table_args__ = (
        UniqueConstraint("war_id", "attacker_tag", "attack_order", name="uq_normal_attack"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"), index=True)
    attacker_tag: Mapped[str] = mapped_column(String(32), index=True)
    defender_tag: Mapped[str] = mapped_column(String(32))
    attack_order: Mapped[int] = mapped_column(Integer)
    attack_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stars: Mapped[int] = mapped_column(Integer)
    destruction_percentage: Mapped[float] = mapped_column(Float)
    attacker_town_hall: Mapped[int | None] = mapped_column(Integer)
    defender_town_hall: Mapped[int | None] = mapped_column(Integer)
    raw_attack_data: Mapped[dict[str, Any]] = mapped_column(JSONB)


class PlayerWarStatistic(Timestamped, Base):
    __tablename__ = "player_war_statistics"
    __table_args__ = (UniqueConstraint("war_id", "player_tag", name="uq_player_war_stat"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"), index=True)
    player_tag: Mapped[str] = mapped_column(String(32), index=True)
    selected: Mapped[bool] = mapped_column(Boolean)
    actual_attacks: Mapped[int] = mapped_column(Integer)
    expected_attacks: Mapped[int] = mapped_column(Integer)
    missed_attacks: Mapped[int] = mapped_column(Integer)
    bad_attacks: Mapped[int] = mapped_column(Integer)
    total_stars: Mapped[int] = mapped_column(Integer)
    average_percentage: Mapped[float | None] = mapped_column(Float)


class Recommendation(Timestamped, Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        UniqueConstraint("clan_id", "player_tag", "analysis_key", name="uq_recommendation_run"),
        Index("ix_recommendations_clan_player", "clan_id", "player_tag"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"))
    player_tag: Mapped[str] = mapped_column(String(32))
    analysis_key: Mapped[str] = mapped_column(String(64))
    recommended: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(Text)
    participating_wars: Mapped[int] = mapped_column(Integer)
    missed_attacks: Mapped[int] = mapped_column(Integer)
    bad_attacks: Mapped[int] = mapped_column(Integer)
    combined_issues: Mapped[int] = mapped_column(Integer)
    considered_war_ids: Mapped[list[int]] = mapped_column(JSONB, default=list)


class Notification(Timestamped, Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("war_id", "notification_type", name="uq_notification"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"))
    notification_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class OutboxMessage(Timestamped, Base):
    """Durable intent for an external Telegram side effect.

    Telegram has no idempotency key, therefore this is at-least-once delivery. A retry after
    a process crash after Telegram accepts a request can still duplicate a message.
    """

    __tablename__ = "outbox_messages"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_outbox_idempotency"),
        Index("ix_outbox_status_next_attempt", "status", "next_attempt_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"), index=True)
    war_id: Mapped[int | None] = mapped_column(
        ForeignKey("wars.id", ondelete="CASCADE"), index=True
    )
    excel_report_id: Mapped[int | None] = mapped_column(
        ForeignKey("excel_reports.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(32))
    idempotency_key: Mapped[str] = mapped_column(String(160))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OutboxDelivery(Timestamped, Base):
    __tablename__ = "outbox_deliveries"
    __table_args__ = (
        UniqueConstraint("outbox_message_id", "telegram_chat_id", name="uq_outbox_recipient"),
        Index("ix_outbox_delivery_status_due", "status", "next_attempt_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    outbox_message_id: Mapped[int] = mapped_column(
        ForeignKey("outbox_messages.id", ondelete="CASCADE"), index=True
    )
    telegram_chat_id: Mapped[int] = mapped_column(BigInteger)
    recipient_type: Mapped[str] = mapped_column(String(16), default="UNKNOWN")
    admin_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("admin_users.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    claim_token: Mapped[str | None] = mapped_column(String(36))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    report_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class ExcelReport(Timestamped, Base):
    __tablename__ = "excel_reports"
    __table_args__ = (UniqueConstraint("war_id", "report_type", name="uq_excel_report"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"))
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"))
    report_type: Mapped[str] = mapped_column(String(32))
    file_name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(Text)
    checksum: Mapped[str | None] = mapped_column(String(64))
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_revision: Mapped[str | None] = mapped_column(String(64))
    revision_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )


class ApiSnapshot(Base):
    __tablename__ = "api_snapshots"
    __table_args__ = (UniqueConstraint("war_id", "payload_hash", name="uq_snapshot_hash"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    war_id: Mapped[int] = mapped_column(ForeignKey("wars.id", ondelete="CASCADE"))
    payload_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )


class CWLSeason(Timestamped, Base):
    __tablename__ = "cwl_seasons"
    __table_args__ = (UniqueConstraint("clan_id", "season", name="uq_cwl_season"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"))
    season: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(32))
    group_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    last_group_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    participant_baseline: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default="{}"
    )


class CWLDiscovery(Timestamped, Base):
    __tablename__ = "cwl_discoveries"
    __table_args__ = (
        UniqueConstraint("clan_id", "season", "war_tag", name="uq_cwl_discovery"),
        Index("ix_cwl_discovery_due", "status", "next_attempt_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"))
    season: Mapped[str] = mapped_column(String(16))
    war_tag: Mapped[str] = mapped_column(String(32))
    round_index: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="OWN_PENDING")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(256))
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reconciliation_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reconciliation_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    clan_id: Mapped[int | None] = mapped_column(
        ForeignKey("clans.id", ondelete="SET NULL"), index=True
    )
    actor_telegram_user_id: Mapped[int | None] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )


class CWLWar(Timestamped, Base):
    __tablename__ = "cwl_wars"
    __table_args__ = (UniqueConstraint("clan_id", "war_tag", name="uq_cwl_war_perspective"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    cwl_season_id: Mapped[int] = mapped_column(ForeignKey("cwl_seasons.id", ondelete="CASCADE"))
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"))
    war_tag: Mapped[str] = mapped_column(String(32))
    round_index: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(32))
    team_size: Mapped[int] = mapped_column(Integer)
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    data_completeness: Mapped[str] = mapped_column(
        String(16), default="UNKNOWN", server_default="UNKNOWN"
    )
    last_snapshot_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    report_error: Mapped[str | None] = mapped_column(String(256))
    diagnostic: Mapped[str | None] = mapped_column(String(256))


class CWLWarMember(Timestamped, Base):
    __tablename__ = "cwl_war_members"
    __table_args__ = (UniqueConstraint("cwl_war_id", "player_tag", name="uq_cwl_war_member"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    cwl_war_id: Mapped[int] = mapped_column(ForeignKey("cwl_wars.id", ondelete="CASCADE"))
    player_tag: Mapped[str] = mapped_column(String(32))
    player_name: Mapped[str] = mapped_column(String(128))
    town_hall: Mapped[int | None] = mapped_column(Integer)
    map_position: Mapped[int | None] = mapped_column(Integer)


class CWLAttack(Timestamped, Base):
    __tablename__ = "cwl_attacks"
    __table_args__ = (
        UniqueConstraint("cwl_war_id", "attacker_tag", "attack_order", name="uq_cwl_attack"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    cwl_war_id: Mapped[int] = mapped_column(ForeignKey("cwl_wars.id", ondelete="CASCADE"))
    attacker_tag: Mapped[str] = mapped_column(String(32))
    defender_tag: Mapped[str] = mapped_column(String(32))
    attack_order: Mapped[int] = mapped_column(Integer)
    stars: Mapped[int] = mapped_column(Integer)
    destruction_percentage: Mapped[float] = mapped_column(Float)
    attacker_town_hall: Mapped[int | None] = mapped_column(Integer)
    defender_town_hall: Mapped[int | None] = mapped_column(Integer)
    raw_attack_data: Mapped[dict[str, Any]] = mapped_column(JSONB)


class CWLExcelReport(Timestamped, Base):
    __tablename__ = "cwl_excel_reports"
    __table_args__ = (UniqueConstraint("cwl_war_id", "report_type", name="uq_cwl_excel_report"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    cwl_war_id: Mapped[int] = mapped_column(ForeignKey("cwl_wars.id", ondelete="CASCADE"))
    clan_id: Mapped[int] = mapped_column(ForeignKey("clans.id", ondelete="CASCADE"))
    report_type: Mapped[str] = mapped_column(String(32), default="CWL")
    file_name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(Text)
    checksum: Mapped[str | None] = mapped_column(String(64))
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_revision: Mapped[str | None] = mapped_column(String(64))
    revision_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
