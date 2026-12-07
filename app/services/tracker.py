from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.clash_client import ClashApiClient
from app.api.exceptions import ClashApiError, ClashApiMalformed, ClashApiNotFound
from app.api.war_validation import validate_group, validate_war
from app.models import (
    Clan,
    CWLDiscovery,
    CWLSeason,
    PlayerWarStatistic,
    War,
    WarMember,
)
from app.services.analytics_service import WarAnalyticsService
from app.services.cwl_service import CWLService, cwl_perspective
from app.services.notification_service import NotificationService, due_threshold
from app.services.outbox_service import OutboxService, OutboxWorker
from app.services.recommendation_service import RecommendationService
from app.services.report_service import ReportService
from app.services.war_sync_service import WarPayloadSource, WarSyncService

logger = logging.getLogger(__name__)
CWL_OUTSTANDING = ("OWN_PENDING", "OWN_ACTIVE", "FAILED_RETRYABLE", "OWN_RECONCILING")
CWL_BATCH_SIZE = 8


class Tracker:
    """Normal sync is completed for all clans before bounded CWL discovery begins."""

    def __init__(
        self, factory: async_sessionmaker, client: ClashApiClient, reports_dir, bot: Bot
    ) -> None:
        self.factory, self.client, self.reports_dir, self.bot = factory, client, reports_dir, bot
        self._sync_lock = asyncio.Lock()

    async def sync_all(self) -> None:
        if self._sync_lock.locked():
            return
        # Shared process/database guard; closing a disconnected lease releases the lock.
        async with self._sync_lock, self.factory() as lease:
            acquired = await lease.scalar(text("SELECT pg_try_advisory_lock(1930093001)"))
            if not acquired:
                return
            try:
                await self._sync_pass()
            finally:
                await lease.execute(text("SELECT pg_advisory_unlock(1930093001)"))

    async def _sync_pass(self) -> None:
        async with self.factory() as session:
            clans = list(
                (
                    await session.execute(
                        select(Clan.id, Clan.last_synced_at, Clan.settings).where(
                            Clan.enabled.is_(True)
                        )
                    )
                ).all()
            )
        clan_ids = [row.id for row in clans]
        for clan_id in clan_ids:
            try:
                await self._sync_normal_clan(clan_id)
            except Exception:
                await self._record_error(
                    clan_id, "UnexpectedSyncError", "Normal sync failed", endpoint="normal"
                )
                logger.exception("clan_normal_sync_unexpected", extra={"clan_id": clan_id})
        for clan_id in clan_ids:
            try:
                await self._sync_cwl_clan(clan_id)
            except Exception:
                await self._record_error(
                    clan_id, "UnexpectedSyncError", "CWL sync failed", endpoint="cwl"
                )
                logger.exception("clan_cwl_sync_unexpected", extra={"clan_id": clan_id})

    async def deliver_outbox(self) -> None:
        await OutboxWorker(self.factory, self.bot, self.reports_dir).deliver_pending()

    async def _clan_tag_and_attempt(self, clan_id: int, endpoint: str = "normal") -> str | None:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan or not clan.enabled:
                return None
            health = dict(clan.endpoint_health or {})
            state = dict(health.get(endpoint, {}))
            due = state.get("next_attempt_at")
            if due and datetime.fromisoformat(due) > datetime.now(UTC):
                return None
            clan.last_api_attempt_at = datetime.now(UTC)
            state["attempt_at"] = clan.last_api_attempt_at.isoformat()
            health[endpoint] = state
            clan.endpoint_health = health
            await session.commit()
            return clan.clan_tag

    async def _record_success(self, clan_id: int, field: str) -> None:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan:
                return
            setattr(clan, field, datetime.now(UTC))
            endpoint = "normal" if field == "last_normal_success_at" else "cwl"
            health = dict(clan.endpoint_health or {})
            state = dict(health.get(endpoint, {}))
            state.update(
                success_at=datetime.now(UTC).isoformat(),
                next_attempt_at=(
                    datetime.now(UTC)
                    + timedelta(seconds=int(clan.settings.get("polling_interval_seconds", 120)))
                ).isoformat(),
            )
            health[endpoint] = state
            clan.endpoint_health = health
            await session.commit()

    async def _record_error(
        self,
        clan_id: int,
        category: str,
        summary: str,
        *,
        endpoint: str = "normal",
        retry_after: float = 60,
    ) -> None:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan:
                return
            clan.last_api_error_at = datetime.now(UTC)
            clan.last_api_error_category = category[:64]
            clan.last_api_error_summary = summary[:256]
            health = dict(clan.endpoint_health or {})
            state = dict(health.get(endpoint, {}))
            state.update(
                error_at=clan.last_api_error_at.isoformat(),
                category=category[:64],
                summary=summary[:256],
                next_attempt_at=(
                    datetime.now(UTC) + timedelta(seconds=max(60, retry_after))
                ).isoformat(),
            )
            health[endpoint] = state
            clan.endpoint_health = health
            await session.commit()

    async def _sync_normal_clan(self, clan_id: int) -> None:
        tag = await self._clan_tag_and_attempt(clan_id)
        if not tag:
            return
        logger.info("clan_normal_sync_start", extra={"clan_id": clan_id})
        try:
            payload = await self.client.get_current_war(tag)
            await self._persist_normal(clan_id, payload)
        except ClashApiError as exc:
            await self._record_error(
                clan_id,
                type(exc).__name__,
                "Normal-war API request failed",
                retry_after=getattr(exc, "retry_after", 60),
            )
            logger.warning("clan_normal_sync_failed", extra={"clan_id": clan_id})
            return
        await self._record_success(clan_id, "last_normal_success_at")
        logger.info("clan_normal_sync_success", extra={"clan_id": clan_id})

    async def _sync_cwl_clan(self, clan_id: int) -> None:
        try:
            await self._discover_cwl_group(clan_id)
        finally:
            # Group absence, failure, or its cooldown cannot suspend durable jobs.
            await self._reconcile_cwl(clan_id)

    async def _discover_cwl_group(self, clan_id: int) -> None:
        tag = await self._clan_tag_and_attempt(clan_id, "cwl")
        if not tag:
            return
        try:
            group = await self.client.get_league_group(tag)
            await self._upsert_cwl_group(clan_id, group)
        except ClashApiNotFound:
            await self._record_success(clan_id, "last_cwl_success_at")
            return
        except ClashApiError as exc:
            await self._record_error(
                clan_id,
                type(exc).__name__,
                "CWL API request failed",
                endpoint="cwl",
                retry_after=getattr(exc, "retry_after", 60),
            )
            logger.warning("clan_cwl_sync_failed", extra={"clan_id": clan_id})
            return
        await self._record_success(clan_id, "last_cwl_success_at")

    async def _persist_normal(self, clan_id: int, payload: dict) -> None:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan:
                return
            preferences: dict[str, str] = {}
            try:
                roster = await self.client.get_members(clan.clan_tag)
                preferences = {
                    item["tag"]: item.get("warPreference") for item in roster.get("items", [])
                }
            except ClashApiError:
                logger.warning("clan_roster_snapshot_failed", extra={"clan_id": clan_id})
            war = await WarSyncService(session).sync_normal_war(
                clan,
                payload,
                preferences,
                source=WarPayloadSource.NORMAL_CURRENT_WAR,
            )
            if war:
                previous_remaining = war.last_remaining_seconds
                current_remaining = (
                    max(0, int((war.end_time - datetime.now(UTC)).total_seconds()))
                    if war.end_time
                    else None
                )
                if war.state in {"inWar", "warEnded"}:
                    await WarAnalyticsService(session).rebuild_war(war, clan)
                if war.state == "warEnded":
                    player_tags = list(
                        (
                            await session.scalars(
                                select(PlayerWarStatistic.player_tag).where(
                                    PlayerWarStatistic.war_id == war.id,
                                    PlayerWarStatistic.selected.is_(True),
                                )
                            )
                        ).all()
                    )
                    recommendation_service = RecommendationService(session)
                    for player_tag in player_tags:
                        await recommendation_service.for_player(clan, player_tag)
                    report = await ReportService(session, self.reports_dir).generate_normal(
                        war, clan
                    )
                    if war.finalized_at is None:
                        war.finalized_at = datetime.now(UTC)
                    statistics = await self._statistics_text(session, war)
                    completeness_note = (
                        "\n⚠️ Отчёт сформирован по доступным данным; часть истории могла быть пропущена."
                        if war.data_completeness != "COMPLETE"
                        else ""
                    )
                    await OutboxService(session).reserve_report(
                        report,
                        clan,
                        f"КВ завершён.\n\nКлан: {war.clan_name}\nПротивник: {war.opponent_name}\nСтатистика клана: {statistics}\nExcel со статистикой прикреплён.{completeness_note}",
                    )
                elif current_remaining is not None:
                    if war.state != "inWar":
                        war.last_remaining_seconds = current_remaining
                    else:
                        enabled = clan.settings.get("notification_thresholds", {})
                        crossing_window = max(
                            300,
                            min(
                                7200,
                                int(clan.settings.get("polling_interval_seconds", 120)) * 2,
                            ),
                        )
                        threshold = due_threshold(
                            previous_remaining, current_remaining, enabled, crossing_window
                        )
                        if threshold:
                            text = await self._missing_notification_text(session, war, threshold)
                            if text and await NotificationService(session).reserve_notification(
                                war, threshold
                            ):
                                await OutboxService(session).reserve(
                                    clan.id,
                                    "WAR_REMINDER",
                                    f"war-reminder:{war.id}:{threshold}",
                                    {
                                        "text": text,
                                        "notification_type": threshold,
                                        "event_at": datetime.now(UTC).isoformat(),
                                        "snapshot_at": war.last_snapshot_at.isoformat()
                                        if war.last_snapshot_at
                                        else None,
                                        "expires_at": min(
                                            war.end_time or datetime.now(UTC),
                                            datetime.now(UTC) + timedelta(seconds=120),
                                        ).isoformat(),
                                    },
                                    war_id=war.id,
                                )
                                logger.info(
                                    "notification_reserved",
                                    extra={"clan_id": clan.id, "war_id": war.id},
                                )
                            else:
                                logger.info(
                                    "notification_skipped",
                                    extra={"clan_id": clan.id, "war_id": war.id},
                                )
                        war.last_remaining_seconds = current_remaining
            clan.last_synced_at = datetime.now(UTC)
            await session.commit()

    async def _persist_cwl(self, clan_id: int, group: dict) -> None:
        await self._upsert_cwl_group(clan_id, group)
        await self._reconcile_cwl(clan_id)

    async def _upsert_cwl_group(self, clan_id: int, group: dict) -> None:
        validate_group(group)
        season = group.get("season")
        if not isinstance(season, str) or not isinstance(group.get("rounds"), list):
            raise ClashApiMalformed("Invalid league group")
        now = datetime.now(UTC)
        group_state = str(group.get("state", "unknown"))
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan:
                return
            stored_season = await session.scalar(
                select(CWLSeason).where(CWLSeason.clan_id == clan_id, CWLSeason.season == season)
            )
            if stored_season is None:
                stored_season = CWLSeason(clan_id=clan_id, season=season, state=group_state)
                session.add(stored_season)
            stored_season.state = group_state
            stored_season.group_snapshot = group
            stored_season.last_group_success_at = now
            baseline = dict(stored_season.participant_baseline or {})
            for side in group.get("clans", []):
                if side.get("tag") == clan.clan_tag:
                    for member in side.get("members", []):
                        baseline.setdefault(
                            member["tag"],
                            {
                                "name": member.get("name", member["tag"]),
                                "source": "GROUP_OBSERVED",
                                "first_seen_at": now.isoformat(),
                            },
                        )
            stored_season.participant_baseline = baseline
            for index, round_ in enumerate(group.get("rounds", []), 1):
                for raw_tag in round_.get("warTags", []):
                    war_tag = raw_tag if raw_tag != "#0" else f"PLACEHOLDER:{index}"
                    row = await session.scalar(
                        select(CWLDiscovery).where(
                            CWLDiscovery.clan_id == clan_id,
                            CWLDiscovery.season == season,
                            CWLDiscovery.war_tag == war_tag,
                        )
                    )
                    if row is None:
                        session.add(
                            CWLDiscovery(
                                clan_id=clan_id,
                                season=season,
                                war_tag=war_tag,
                                round_index=index,
                                status="PLACEHOLDER" if raw_tag == "#0" else "OWN_PENDING",
                                next_attempt_at=now if raw_tag != "#0" else None,
                            )
                        )
            await session.commit()

    async def _reconcile_cwl(self, clan_id: int) -> None:
        # Public sync_all retains its global process/DB guard. This per-clan
        # session lock also serializes reconciliation entrypoints across instances.
        async with self.factory() as lease:
            if not await lease.scalar(
                select(Clan.id).where(Clan.id == clan_id, Clan.enabled.is_(True))
            ):
                return
            acquired = await lease.scalar(
                text("SELECT pg_try_advisory_lock(19301001, :clan_id)"), {"clan_id": clan_id}
            )
            if not acquired:
                return
            try:
                await self._reconcile_cwl_jobs(clan_id)
            finally:
                await lease.execute(
                    text("SELECT pg_advisory_unlock(19301001, :clan_id)"), {"clan_id": clan_id}
                )

    async def _reconcile_cwl_jobs(self, clan_id: int) -> None:
        now = datetime.now(UTC)
        async with self.factory() as session:
            # Sweep every outstanding season, including jobs under a future
            # Retry-After. Expiration spends no network slots and needs no group.
            await session.execute(
                update(CWLDiscovery)
                .where(
                    CWLDiscovery.clan_id == clan_id,
                    CWLDiscovery.status.in_(CWL_OUTSTANDING),
                    or_(
                        CWLDiscovery.reconciliation_deadline <= now,
                        CWLDiscovery.reconciliation_attempts >= 24,
                    ),
                )
                .values(
                    status="OWN_FINAL_PARTIAL",
                    next_attempt_at=None,
                    last_error="Final reconciliation budget exhausted; last facts retained.",
                    last_error_at=now,
                )
            )
            await session.commit()
            # Round-robin by season, least recently attempted first. Reserving
            # an attempt below advances updated_at even if the process crashes.
            progress = (
                select(
                    CWLDiscovery.season, func.max(CWLDiscovery.updated_at).label("last_progress")
                )
                .where(CWLDiscovery.clan_id == clan_id)
                .group_by(CWLDiscovery.season)
                .subquery()
            )
            ranked = (
                select(
                    CWLDiscovery.id,
                    CWLDiscovery.updated_at,
                    progress.c.last_progress,
                    func.row_number()
                    .over(
                        partition_by=CWLDiscovery.season,
                        order_by=(CWLDiscovery.updated_at.asc().nulls_first(), CWLDiscovery.id),
                    )
                    .label("season_position"),
                )
                .join(progress, progress.c.season == CWLDiscovery.season)
                .where(
                    CWLDiscovery.clan_id == clan_id,
                    CWLDiscovery.status.in_(CWL_OUTSTANDING),
                    CWLDiscovery.war_tag != "#0",
                    ~CWLDiscovery.war_tag.startswith("PLACEHOLDER:"),
                    or_(
                        CWLDiscovery.next_attempt_at.is_(None), CWLDiscovery.next_attempt_at <= now
                    ),
                )
                .subquery()
            )
            discovery_ids = list(
                (
                    await session.scalars(
                        select(ranked.c.id)
                        .order_by(
                            ranked.c.season_position,
                            ranked.c.last_progress.asc().nulls_first(),
                            ranked.c.updated_at.asc().nulls_first(),
                            ranked.c.id,
                        )
                        .limit(CWL_BATCH_SIZE)
                    )
                ).all()
            )

        for discovery_id in discovery_ids:  # bounded concurrency of one per clan cycle
            async with self.factory() as session:
                discovery = await session.get(CWLDiscovery, discovery_id)
                clan = await session.get(Clan, clan_id)
                if not discovery or not clan:
                    continue
                if discovery.reconciliation_deadline and (
                    discovery.reconciliation_deadline <= datetime.now(UTC)
                    or discovery.reconciliation_attempts >= 24
                ):
                    discovery.status = "OWN_FINAL_PARTIAL"
                    discovery.last_error = (
                        "Final reconciliation budget exhausted; last facts retained."
                    )
                    discovery.next_attempt_at = None
                    discovery.last_error_at = datetime.now(UTC)
                    await session.commit()
                    continue
                if discovery.reconciliation_deadline:
                    discovery.reconciliation_attempts += 1
                discovery.updated_at = datetime.now(UTC)
                discovery.next_attempt_at = datetime.now(UTC) + timedelta(minutes=2)
                await session.commit()
                war_tag = discovery.war_tag
                round_index = discovery.round_index
                season = discovery.season
            try:
                payload = await self.client.get_cwl_war(war_tag)
                validate_war(payload, cwl=True)
            except ClashApiError as exc:
                async with self.factory() as session:
                    discovery = await session.get(CWLDiscovery, discovery_id)
                    if discovery:
                        discovery.status = "FAILED_RETRYABLE"
                        discovery.attempts += 1
                        discovery.last_error = type(exc).__name__
                        discovery.last_error_at = datetime.now(UTC)
                        discovery.error_history = [
                            *(discovery.error_history or [])[-19:],
                            {"at": datetime.now(UTC).isoformat(), "category": type(exc).__name__},
                        ]
                        discovery.next_attempt_at = datetime.now(UTC) + timedelta(
                            seconds=max(
                                getattr(exc, "retry_after", 0),
                                min(900, 2 ** min(discovery.attempts, 9)),
                            )
                        )
                        await session.commit()
                continue

            async with self.factory() as session:
                discovery = await session.get(CWLDiscovery, discovery_id)
                clan = await session.get(Clan, clan_id)
                if not discovery or not clan:
                    continue
                if cwl_perspective(clan.clan_tag, payload) is None:
                    discovery.status = "FOREIGN"
                    discovery.next_attempt_at = None
                    discovery.last_error = None
                    logger.info(
                        "cwl_discovery_foreign",
                        extra={"clan_id": clan_id, "discovery_id": discovery_id},
                    )
                else:
                    war = await CWLService(session).sync_war(
                        clan,
                        season,
                        round_index,
                        war_tag,
                        payload,
                    )
                    if war and war.diagnostic and war.diagnostic.startswith("Ignored"):
                        discovery.status = "FAILED_RETRYABLE"
                        discovery.last_error = war.diagnostic
                        discovery.last_error_at = datetime.now(UTC)
                        discovery.next_attempt_at = datetime.now(UTC) + timedelta(minutes=5)
                        await session.commit()
                        continue
                    if war and war.state == "warEnded":
                        if discovery.reconciliation_deadline is None:
                            discovery.reconciliation_deadline = datetime.now(UTC) + timedelta(
                                hours=24
                            )
                        try:
                            await ReportService(session, self.reports_dir).generate_cwl(war, clan)
                        except (OSError, ValueError):
                            war.report_error = "Daily report generation failed."
                            discovery.status = "FAILED_RETRYABLE"
                            discovery.next_attempt_at = datetime.now(UTC) + timedelta(minutes=5)
                        else:
                            war.report_error = None
                            discovery.status = (
                                "OWN_COMPLETE"
                                if war.data_completeness == "COMPLETE"
                                else "OWN_RECONCILING"
                            )
                            discovery.next_attempt_at = (
                                None
                                if discovery.status == "OWN_COMPLETE"
                                else datetime.now(UTC)
                                + timedelta(
                                    minutes=5 * max(1, min(12, discovery.reconciliation_attempts))
                                )
                            )
                    else:
                        discovery.status = "OWN_ACTIVE"
                        discovery.next_attempt_at = datetime.now(UTC) + timedelta(minutes=2)
                    logger.info(
                        "cwl_discovery_own",
                        extra={
                            "clan_id": clan_id,
                            "discovery_id": discovery_id,
                            "status": discovery.status,
                        },
                    )
                    discovery.last_error = None
                    discovery.last_error_at = None
                await session.commit()

    async def _missing_notification_text(self, session, war: War, threshold: str) -> str | None:
        rows = (
            await session.execute(
                select(WarMember, PlayerWarStatistic)
                .join(
                    PlayerWarStatistic,
                    (PlayerWarStatistic.war_id == war.id)
                    & (PlayerWarStatistic.player_tag == WarMember.player_tag),
                )
                .where(
                    WarMember.war_id == war.id,
                    PlayerWarStatistic.selected.is_(True),
                    PlayerWarStatistic.missed_attacks > 0,
                )
            )
        ).all()
        if not rows:
            return None
        labels = "\n".join(
            f"🔴 {member.player_name} — {stat.missed_attacks} атак(и) не выполнено"
            for member, stat in rows
        )
        if len(labels.encode("utf-16-le")) // 2 > 3400:
            return f"⚔️ До конца КВ осталось {threshold}.\nНе выполнили все атаки: {len(rows)} участников; осталось {sum(stat.missed_attacks for _, stat in rows)} атак.\nПолный список: меню → War Room → выберите клан."
        return f"⚔️ До конца КВ осталось {threshold}.\nНе все атаки выполнены.\n{labels}"

    async def _statistics_text(self, session, war: War) -> str:
        stats = (
            await session.scalars(
                select(PlayerWarStatistic).where(PlayerWarStatistic.war_id == war.id)
            )
        ).all()
        return f"{sum(item.total_stars for item in stats)} ⭐, {sum(item.actual_attacks for item in stats)}/{sum(item.expected_attacks for item in stats)} атак"
