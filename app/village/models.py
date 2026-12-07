from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base


class VillageUser(Base):
    __tablename__ = "village_users"
    __table_args__ = (CheckConstraint("telegram_user_id > 0", name="ck_village_user_id"),)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VillageCalculationPoint(Base):
    __tablename__ = "village_calculation_points"
    __table_args__ = (
        CheckConstraint("village IN ('home','builder')", name="ck_village_calculation_side"),
        CheckConstraint(
            "octet_length(payload::text) <= 2097152", name="ck_village_calculation_size"
        ),
        Index(
            "ix_village_calculation_time", "account_id", "catalogue_version", "village", "source_at"
        ),
    )
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("village_observations.id", ondelete="RESTRICT"), primary_key=True
    )
    village: Mapped[str] = mapped_column(String(16), primary_key=True)
    catalogue_version: Mapped[str] = mapped_column(String(128), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    source_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    semantic_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class VillageCalculationCursor(Base):
    __tablename__ = "village_calculation_cursors"
    __table_args__ = (
        CheckConstraint("last_observation_id >= 0", name="ck_village_calculation_cursor"),
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("village_accounts.id", ondelete="RESTRICT"), primary_key=True
    )
    catalogue_version: Mapped[str] = mapped_column(String(128), primary_key=True)
    last_observation_id: Mapped[int] = mapped_column(server_default="0")
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VillageUpgradeInterval(Base):
    __tablename__ = "village_upgrade_intervals"
    __table_args__ = (
        CheckConstraint("village IN ('home','builder')", name="ck_village_upgrade_side"),
        CheckConstraint("lower_at < upper_at", name="ck_village_upgrade_bounds"),
        CheckConstraint("quality IN ('OBSERVED','CONFLICT')", name="ck_village_upgrade_quality"),
        CheckConstraint("octet_length(payload::text) <= 2097152", name="ck_village_upgrade_size"),
        Index(
            "ix_village_upgrade_time",
            "account_id",
            "catalogue_version",
            "village",
            "active",
            "upper_at",
        ),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    village: Mapped[str] = mapped_column(String(16))
    catalogue_version: Mapped[str] = mapped_column(String(128))
    lower_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    upper_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    before_hash: Mapped[str | None] = mapped_column(String(64))
    after_hash: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    quality: Mapped[str] = mapped_column(String(16))
    active: Mapped[bool] = mapped_column(server_default=text("true"))


class VillageProfileFact(Base):
    __tablename__ = "village_profile_facts"
    __table_args__ = (
        UniqueConstraint("account_id", "request_key", name="uq_village_profile_request"),
        CheckConstraint("octet_length(payload::text) <= 262144", name="ck_village_profile_size"),
        Index("ix_village_profile_account", "account_id", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    request_key: Mapped[str] = mapped_column(String(32))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    content_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class VillageProfileHistoryPoint(Base):
    """Corrected derived memory alongside immutable original API facts."""

    __tablename__ = "village_profile_history_points"
    fact_id: Mapped[int] = mapped_column(
        ForeignKey("village_profile_facts.id", ondelete="RESTRICT"), primary_key=True
    )
    progress: Mapped[dict[str, Any]] = mapped_column(JSONB)


class VillageProfileMemory(Base):
    """Versioned anti-duplicate read model, never current observed levels."""

    __tablename__ = "village_profile_memories"
    account_id: Mapped[int] = mapped_column(
        ForeignKey("village_accounts.id", ondelete="RESTRICT"), primary_key=True
    )
    catalogue_version: Mapped[str] = mapped_column(String(128), primary_key=True)
    progress: Mapped[dict[str, Any]] = mapped_column(JSONB)


class VillageProfileState(Base):
    __tablename__ = "village_profile_states"
    account_id: Mapped[int] = mapped_column(
        ForeignKey("village_accounts.id", ondelete="RESTRICT"), primary_key=True
    )
    fact_id: Mapped[int] = mapped_column(
        ForeignKey("village_profile_facts.id", ondelete="RESTRICT")
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class VillageProfileJob(Base):
    __tablename__ = "village_profile_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','RUNNING','IDLE','CANCELLED','DEAD')",
            name="ck_village_profile_job_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_village_profile_attempts"),
        Index("ix_village_profile_due", "status", "next_due"),
    )
    link_id: Mapped[int] = mapped_column(
        ForeignKey("village_links.id", ondelete="RESTRICT"), primary_key=True
    )
    generation: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    next_due: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claim_key: Mapped[str | None] = mapped_column(String(32))
    attempts: Mapped[int] = mapped_column(server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(32))


class VillageProfileBudget(Base):
    __tablename__ = "village_profile_budgets"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    next_allowed: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    circuit_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VillageAccount(Base):
    __tablename__ = "village_accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    player_tag: Mapped[str] = mapped_column(String(32), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VillageLink(Base):
    __tablename__ = "village_links"
    __table_args__ = (
        Index(
            "uq_village_active_owner",
            "account_id",
            unique=True,
            postgresql_where=text("unlinked_at IS NULL"),
        ),
        Index("ix_village_links_actor", "telegram_user_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    telegram_user_id: Mapped[int] = mapped_column(
        ForeignKey("village_users.telegram_user_id", ondelete="RESTRICT")
    )
    generation: Mapped[str] = mapped_column(String(32), unique=True)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    unlinked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    preferences: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")


class VillageVerificationFlow(Base):
    """Only tag/nonce/deadline: NEVER a player's verification token."""

    __tablename__ = "village_verification_flows"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','VERIFYING','CANCELLED','DONE')", name="ck_village_flow_status"
        ),
    )
    telegram_user_id: Mapped[int] = mapped_column(
        ForeignKey("village_users.telegram_user_id", ondelete="CASCADE"), primary_key=True
    )
    player_tag: Mapped[str] = mapped_column(String(32))
    nonce: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))


class VillageVerificationLimit(Base):
    """Bounded actor/tag counters, containing neither request body nor response."""

    __tablename__ = "village_verification_limits"
    __table_args__ = (CheckConstraint("attempts >= 0", name="ck_village_attempts"),)
    bucket: Mapped[str] = mapped_column(String(80), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column()


class VillageImportPreview(Base):
    __tablename__ = "village_import_previews"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING','CANCELLED','DONE')", name="ck_village_preview_status"
        ),
        CheckConstraint("octet_length(payload::text) <= 2097152", name="ck_village_preview_size"),
        Index("ix_village_preview_expiry", "expires_at"),
    )
    nonce: Mapped[str] = mapped_column(String(32), primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("village_links.id", ondelete="RESTRICT"))
    generation: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))
    raw_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    observation_id: Mapped[int | None] = mapped_column(
        ForeignKey("village_observations.id", ondelete="RESTRICT")
    )


class VillageObservation(Base):
    """Immutable accepted owner-provided facts, not approved calculation results."""

    __tablename__ = "village_observations"
    __table_args__ = (
        UniqueConstraint("account_id", "import_key", name="uq_village_observation_import"),
        CheckConstraint(
            "octet_length(payload::text) <= 2097152", name="ck_village_observation_size"
        ),
        Index("ix_village_observation_account", "account_id", "received_at"),
        Index("ix_village_observation_capture", "account_id", "source_at"),
        Index("ix_village_observation_id", "account_id", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    import_key: Mapped[str] = mapped_column(String(64))
    raw_hash: Mapped[str] = mapped_column(String(64))
    gameplay_hash: Mapped[str] = mapped_column(String(64))
    source_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    schema_version: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class VillageSectionState(Base):
    """Per-section provenance; missing sections never overwrite known facts."""

    __tablename__ = "village_section_states"
    __table_args__ = (CheckConstraint("revision > 0", name="ck_village_state_revision"),)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("village_accounts.id", ondelete="RESTRICT"), primary_key=True
    )
    section: Mapped[str] = mapped_column(String(32), primary_key=True)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("village_observations.id", ondelete="RESTRICT")
    )
    source_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column()
    records: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class VillageStateChange(Base):
    """Observed section change only; not a fabricated completed-upgrade count."""

    __tablename__ = "village_state_changes"
    __table_args__ = (
        UniqueConstraint("observation_id", "section", name="uq_village_state_change"),
        Index("ix_village_change_account", "account_id", "upper_at"),
        CheckConstraint("upper_at > lower_at", name="ck_village_change_interval"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("village_observations.id", ondelete="RESTRICT")
    )
    section: Mapped[str] = mapped_column(String(32))
    lower_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    upper_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    before: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    after: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class VillageChronologyPoint(Base):
    __tablename__ = "village_chronology_points"
    __table_args__ = (Index("ix_village_point_time", "account_id", "section", "source_at"),)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("village_observations.id", ondelete="RESTRICT"), primary_key=True
    )
    section: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    source_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    semantic_hash: Mapped[str] = mapped_column(String(64))


class VillageChronologyRevision(Base):
    __tablename__ = "village_chronology_revisions"
    __table_args__ = (
        UniqueConstraint("observation_id", "section", name="uq_village_chronology_revision"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("village_observations.id", ondelete="RESTRICT")
    )
    section: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VillageChronologyInterval(Base):
    __tablename__ = "village_chronology_intervals"
    __table_args__ = (
        CheckConstraint("upper_at > lower_at", name="ck_village_derived_interval"),
        CheckConstraint("quality IN ('OBSERVED','CONFLICT')", name="ck_village_derived_quality"),
        Index("ix_village_derived_time", "account_id", "active", "upper_at"),
    )
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    event_key: Mapped[str] = mapped_column(String(64))
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("village_chronology_revisions.id", ondelete="RESTRICT")
    )
    account_id: Mapped[int] = mapped_column(ForeignKey("village_accounts.id", ondelete="RESTRICT"))
    section: Mapped[str] = mapped_column(String(32))
    lower_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    upper_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    before_hash: Mapped[str | None] = mapped_column(String(64))
    after_hash: Mapped[str | None] = mapped_column(String(64))
    quality: Mapped[str] = mapped_column(String(16))
    active: Mapped[bool] = mapped_column()


class VillageChronologyCursor(Base):
    __tablename__ = "village_chronology_cursors"
    account_id: Mapped[int] = mapped_column(
        ForeignKey("village_accounts.id", ondelete="RESTRICT"), primary_key=True
    )
    last_observation_id: Mapped[int] = mapped_column(server_default="0")
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
