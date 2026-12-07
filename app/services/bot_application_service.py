from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.clash_client import ClashApiClient
from app.bot.labels import date_text, state_label
from app.domain import DataCompleteness
from app.models import (
    AdminUser,
    Attack,
    AuditEvent,
    Clan,
    ClanAdmin,
    CWLDiscovery,
    CWLExcelReport,
    CWLWar,
    ExcelReport,
    OutboxDelivery,
    OutboxMessage,
    Player,
    PlayerWarStatistic,
    War,
    WarMember,
)
from app.services.authorization_service import AddClanResult, AuthorizationService
from app.services.clan_service import ClanService
from app.services.health_service import health_state
from app.services.recommendation_service import RecommendationResult, RecommendationService
from app.services.report_integrity import inspection_integrity


class BotApplicationService:
    """Database-backed use cases consumed by the Telegram transport layer."""

    def __init__(
        self,
        factory: async_sessionmaker,
        client: ClashApiClient,
        bootstrap_admin_ids: set[int],
    ) -> None:
        self.factory = factory
        self.client = client
        self.bootstrap_admin_ids = bootstrap_admin_ids

    async def bootstrap_admin(
        self, telegram_user_id: int, username: str | None, display_name: str | None
    ) -> bool:
        async with self.factory() as session:
            user = await AuthorizationService(session).bootstrap_user(
                telegram_user_id,
                self.bootstrap_admin_ids,
                username=username,
                display_name=display_name,
            )
            await session.commit()
            return user is not None

    async def can_access(self, telegram_user_id: int, clan_id: int) -> bool:
        async with self.factory() as session:
            user = await self._user(session, telegram_user_id)
            return bool(user and await AuthorizationService(session).can_access_clan(user, clan_id))

    async def accessible_clans(self, telegram_user_id: int) -> list[tuple[int, str, str]]:
        async with self.factory() as session:
            user = await self._user(session, telegram_user_id)
            if not user:
                return []
            query = select(Clan.id, Clan.clan_name, Clan.clan_tag).where(Clan.enabled.is_(True))
            if not user.is_global_operator:
                query = query.join(ClanAdmin, ClanAdmin.clan_id == Clan.id).where(
                    ClanAdmin.admin_user_id == user.id
                )
            rows = (await session.execute(query.order_by(Clan.clan_name, Clan.clan_tag))).all()
            return [(row.id, row.clan_name, row.clan_tag) for row in rows]

    async def clan_id_for_tag(self, telegram_user_id: int, tag: str) -> int | None:
        async with self.factory() as session:
            clan = await session.scalar(select(Clan).where(Clan.clan_tag == tag))
            user = await self._user(session, telegram_user_id)
            if not clan or not user:
                return None
            allowed = await AuthorizationService(session).can_access_clan(user, clan.id)
            return clan.id if allowed else None

    async def is_owner(self, telegram_user_id: int, clan_id: int) -> bool:
        async with self.factory() as session:
            user = await self._user(session, telegram_user_id)
            clan = await session.get(Clan, clan_id)
            return bool(
                user
                and clan
                and await AuthorizationService(session).is_owner_or_operator(user, clan)
            )

    async def add_clan(self, telegram_user_id: int, tag: str) -> AddClanResult:
        async with self.factory() as session:
            actor = await self._user(session, telegram_user_id)
            if actor is None:
                raise PermissionError("admin_required")
            result = await ClanService(session, self.client).add_clan(tag, actor)
            await session.commit()
            return result

    async def disable_clan(self, telegram_user_id: int, tag: str) -> bool:
        async with self.factory() as session:
            clan = await session.scalar(select(Clan).where(Clan.clan_tag == tag))
            user = await self._user(session, telegram_user_id)
            if (
                not clan
                or not user
                or not await AuthorizationService(session).can_access_clan(user, clan.id)
            ):
                return False
            clan.enabled = False
            await session.commit()
            return True

    async def bind_group(self, telegram_user_id: int, tag: str, chat_id: int) -> bool:
        if chat_id >= 0:
            raise ValueError("Registered group id must be negative")
        async with self.factory() as session:
            clan = await session.scalar(select(Clan).where(Clan.clan_tag == tag))
            user = await self._user(session, telegram_user_id)
            if (
                not clan
                or not user
                or not await AuthorizationService(session).can_access_clan(user, clan.id)
            ):
                return False
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": 2000000000 + clan.id}
            )
            session.add(
                AuditEvent(
                    clan_id=clan.id,
                    actor_telegram_user_id=telegram_user_id,
                    event_type="destination_bound",
                    details={"before": clan.notification_chat_id, "after": chat_id},
                )
            )
            clan.notification_chat_id = chat_id
            await session.commit()
            return True

    async def update_timezone(self, telegram_user_id: int, tag: str, timezone: str) -> bool:
        ZoneInfo(timezone)
        async with self.factory() as session:
            clan = await self._authorized_clan(session, telegram_user_id, tag)
            if not clan:
                return False
            previous_timezone = clan.timezone
            clan.timezone = timezone
            session.add(
                AuditEvent(
                    clan_id=clan.id,
                    actor_telegram_user_id=telegram_user_id,
                    event_type="timezone_changed",
                    details={"before": previous_timezone, "after": timezone},
                )
            )
            await session.commit()
            return True

    async def update_threshold(
        self, telegram_user_id: int, tag: str, threshold: str, enabled: bool
    ) -> bool:
        if threshold not in {"24h", "18h", "12h", "6h", "45m"} or not isinstance(enabled, bool):
            raise ValueError("Invalid notification threshold")
        async with self.factory() as session:
            clan = await self._authorized_clan(session, telegram_user_id, tag)
            if not clan:
                return False
            settings = dict(clan.settings)
            thresholds = dict(settings.get("notification_thresholds", {}))
            previous_enabled = thresholds.get(threshold, False)
            thresholds[threshold] = enabled
            settings["notification_thresholds"] = thresholds
            clan.settings = settings
            session.add(
                AuditEvent(
                    clan_id=clan.id,
                    actor_telegram_user_id=telegram_user_id,
                    event_type="threshold_changed",
                    details={"threshold": threshold, "before": previous_enabled, "after": enabled},
                )
            )
            await session.commit()
            return True

    async def update_destination(self, telegram_user_id: int, tag: str, destination: str) -> bool:
        if destination not in {"group", "admins"}:
            raise ValueError("Invalid destination")
        async with self.factory() as session:
            clan = await self._authorized_clan(session, telegram_user_id, tag)
            if not clan:
                return False
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": 2000000000 + clan.id}
            )
            settings = dict(clan.settings)
            settings["notification_destination"] = destination
            session.add(
                AuditEvent(
                    clan_id=clan.id,
                    actor_telegram_user_id=telegram_user_id,
                    event_type="destination_changed",
                    details={
                        "before": clan.settings.get("notification_destination", "admins"),
                        "after": destination,
                    },
                )
            )
            clan.settings = settings
            await session.commit()
            return True

    async def update_setting(
        self, telegram_user_id: int, tag: str, field: str, value: str | int
    ) -> bool:
        limits = {
            "bad_attack_percentage_threshold": (0, 100),
            "bad_attack_stars_threshold": (0, 3),
            "minimum_participating_wars": (3, 10),
            "minimum_combined_issues": (1, 10000),
            "polling_interval_seconds": (30, 3600),
        }
        if field == "bad_attack_operator":
            if value not in {"AND", "OR"}:
                raise ValueError("Invalid operator")
        elif (
            field not in limits
            or not isinstance(value, int)
            or isinstance(value, bool)
            or not limits[field][0] <= value <= limits[field][1]
        ):
            raise ValueError("Invalid setting value")
        async with self.factory() as session:
            clan = await self._authorized_clan(session, telegram_user_id, tag)
            if not clan:
                return False
            settings = dict(clan.settings)
            session.add(
                AuditEvent(
                    clan_id=clan.id,
                    actor_telegram_user_id=telegram_user_id,
                    event_type="setting_changed",
                    details={"field": field, "before": settings.get(field), "after": value},
                )
            )
            settings[field] = value
            clan.settings = settings
            await session.commit()
            return True

    async def grant_admin(
        self, telegram_user_id: int, clan_id: int, target_telegram_user_id: int
    ) -> bool:
        async with self.factory() as session:
            actor = await self._user(session, telegram_user_id)
            clan = await session.get(Clan, clan_id)
            if not actor or not clan:
                raise PermissionError("owner_required")
            created = await AuthorizationService(session).grant_admin(
                actor, clan, target_telegram_user_id
            )
            await session.commit()
            return created

    async def revoke_admin(
        self, telegram_user_id: int, clan_id: int, target_telegram_user_id: int
    ) -> int:
        async with self.factory() as session:
            actor = await self._user(session, telegram_user_id)
            clan = await session.get(Clan, clan_id)
            if not actor or not clan:
                raise PermissionError("owner_required")
            count = await AuthorizationService(session).revoke_admin(
                actor, clan, target_telegram_user_id
            )
            await session.commit()
            return count

    async def retry_reports(self, telegram_user_id: int, tag: str) -> int | None:
        async with self.factory() as session:
            clan = await self._authorized_clan(session, telegram_user_id, tag)
            if not clan:
                return None
            now = datetime.now(UTC)
            result = await session.execute(
                update(OutboxMessage)
                .where(
                    OutboxMessage.clan_id == clan.id,
                    OutboxMessage.kind == "NORMAL_REPORT",
                    OutboxMessage.status.in_(("FAILED_RETRYABLE", "BLOCKED")),
                )
                .values(status="PENDING", next_attempt_at=now, last_error=None)
            )
            job_ids = select(OutboxMessage.id).where(
                OutboxMessage.clan_id == clan.id,
                OutboxMessage.kind == "NORMAL_REPORT",
                OutboxMessage.status == "PENDING",
            )
            await session.execute(
                update(OutboxDelivery)
                .where(
                    OutboxDelivery.outbox_message_id.in_(job_ids),
                    OutboxDelivery.status == "FAILED_RETRYABLE",
                )
                .values(status="PENDING", next_attempt_at=now, last_error=None)
            )
            await session.commit()
            return int(getattr(result, "rowcount", 0) or 0)

    async def recommendation(
        self, telegram_user_id: int, clan_tag: str, player_tag: str
    ) -> RecommendationResult | None:
        async with self.factory() as session:
            clan = await self._authorized_clan(session, telegram_user_id, clan_tag)
            if not clan:
                return None
            return await RecommendationService(session).for_player(clan, player_tag, persist=False)

    async def clan_screen(self, clan_id: int) -> str:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
        if not clan:
            return "Клан не найден."
        return (
            f"🏰 {clan.clan_name}\n\nТег: {clan.clan_tag}\n"
            f"Статус: {'включён' if clan.enabled else 'отключён'}\n"
            f"Часовой пояс: {clan.timezone}\n"
            f"\nПоследнее обновление: {date_text(clan.last_synced_at, clan.timezone)}"
        )

    async def war_screen(self, clan_id: int) -> str:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan:
                return "Клан не найден."
            current = await self._active_war(session, clan.id)
            if not current:
                return f"⚔️ {clan.clan_name}\n\nСейчас активный КВ не отслеживается."
            participants = (
                await session.scalar(
                    select(func.count())
                    .select_from(WarMember)
                    .where(WarMember.war_id == current.id)
                )
                or 0
            )
            actual = (
                await session.scalar(
                    select(func.count()).select_from(Attack).where(Attack.war_id == current.id)
                )
                or 0
            )
            bad = (
                await session.scalar(
                    select(func.sum(PlayerWarStatistic.bad_attacks)).where(
                        PlayerWarStatistic.war_id == current.id
                    )
                )
                or 0
            )
            expected = participants * current.expected_attacks
        missed = max(0, expected - actual)
        zone = ZoneInfo(clan.timezone)
        start = (
            current.start_time.astimezone(zone).strftime("%d.%m.%Y %H:%M")
            if current.start_time
            else "—"
        )
        end = (
            current.end_time.astimezone(zone).strftime("%d.%m.%Y %H:%M")
            if current.end_time
            else "—"
        )
        remaining = (
            max(0, int((current.end_time - datetime.now(UTC)).total_seconds() // 60))
            if current.end_time
            else None
        )
        remaining_text = (
            f"{remaining // 60} ч {remaining % 60} мин" if remaining is not None else "—"
        )
        return (
            f"⚔️ Клановая война · {current.clan_name}\n\nПротивник: {current.opponent_name}\n"
            f"Статус: {state_label(current.state)}\nРазмер: {current.team_size} × {current.team_size}\n\n"
            f"🕒 Время · {clan.timezone}\nНачало: {start}\nКонец: {end}\nОсталось: {remaining_text}\n\n"
            f"🎯 Атаки\nУчастники: {participants}/{current.team_size}\nАтаки: {actual}/{expected}\n"
            f"Не наблюдалось атак: {missed}\nПлохих атак: {bad}\n\nДанные: {state_label(current.data_completeness)}\n"
            "Подробности по игрокам — в «Атаки и участники»."
        )

    async def settings_screen(self, clan_id: int) -> str:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
        if not clan:
            return "Клан не найден."
        settings = clan.settings
        thresholds = settings.get("notification_thresholds", {})
        threshold_text = " · ".join(
            f"{name} {'✅' if thresholds.get(name, False) else '❌'}"
            for name in ("24h", "18h", "12h", "6h", "45m")
        )
        destination = settings.get("notification_destination", "admins")
        return (
            f"⚙️ Настройки: {clan.clan_name}\n\n"
            f"🎯 Правила рекомендаций\nПлохая атака: ≤{settings.get('bad_attack_percentage_threshold', 50)}% "
            f"{'и' if settings.get('bad_attack_operator', 'AND') == 'AND' else 'или'} "
            f"≤{settings.get('bad_attack_stars_threshold', 1)} ⭐\n"
            f"Минимум войн: {settings.get('minimum_participating_wars', 3)}\n"
            f"Минимум проблем: {settings.get('minimum_combined_issues', 2)}\n"
            f"\n🔔 Уведомления\nНапоминания: {threshold_text}\n"
            f"Доставка: {'группа' if destination == 'group' else 'администраторы в ЛС'}"
            f"\n\n🕒 Обновление\nОпрос API: каждые {settings.get('polling_interval_seconds', 120)} сек.\n"
            f"Часовой пояс: {clan.timezone}"
        )

    async def reports_screen(self, clan_id: int) -> str:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan:
                return "Клан не найден."
            normal = list(
                (
                    await session.scalars(
                        select(ExcelReport)
                        .where(ExcelReport.clan_id == clan.id)
                        .order_by(ExcelReport.generated_at.desc())
                        .limit(5)
                    )
                ).all()
            )
            cwl = (
                await session.execute(
                    select(CWLExcelReport, CWLWar.round_index)
                    .join(CWLWar, CWLWar.id == CWLExcelReport.cwl_war_id)
                    .where(CWLExcelReport.clan_id == clan.id)
                    .order_by(CWLExcelReport.generated_at.desc())
                    .limit(5)
                )
            ).all()
            deliveries = list(
                (
                    await session.execute(
                        select(
                            OutboxMessage.excel_report_id,
                            OutboxDelivery.status,
                            OutboxDelivery.report_payload,
                        )
                        .join(OutboxDelivery, OutboxDelivery.outbox_message_id == OutboxMessage.id)
                        .where(OutboxMessage.clan_id == clan.id)
                    )
                ).all()
            )
        lines = [f"📁 Последние Excel: {clan.clan_name}", ""]
        for report in normal:
            states = [status for report_id, status, _ in deliveries if report_id == report.id]
            current_sent = sum(
                status == "SENT"
                and bool(report.source_revision)
                and (payload or {}).get("source_revision") == report.source_revision
                for report_id, status, payload in deliveries
                if report_id == report.id
            )
            delivery = (
                "NOT_SENT"
                if not states
                else "SENT"
                if all(status == "SENT" for status in states)
                else "PARTIAL"
                if "SENT" in states
                else "/".join(sorted(set(states)))
            )
            lines.append(
                f"⚔️ Обычный КВ\n{report.file_name}\n"
                f"Файл: {state_label(await inspection_integrity(report.file_path, report.checksum))}\n"
                f"Доставка: {state_label(delivery)} · текущую версию получили: {current_sent}\n"
                f"Источник: {(report.source_revision or 'исторический, не подтверждён')[:64]}\n"
            )
        for report, round_index in cwl:
            lines.append(
                f"🏆 CWL · раунд {round_index}\n{report.file_name}\n"
                f"Файл: {state_label(await inspection_integrity(report.file_path, report.checksum))}\n"
            )
        if len(lines) == 2:
            lines.append("Отчётов пока нет.")
        return (
            "\n".join(lines)
            + "\nПроверка целостности файла обновляется не реже одного раза в 60 секунд."
        )

    async def recommendations_screen(self, clan_id: int) -> str:
        async with self.factory() as session:
            clan = await session.get(Clan, clan_id)
            if not clan:
                return "Клан не найден."
            tags = list(
                (
                    await session.scalars(
                        select(PlayerWarStatistic.player_tag)
                        .join(War, War.id == PlayerWarStatistic.war_id)
                        .where(
                            War.clan_id == clan.id,
                            War.state == "warEnded",
                            War.data_completeness == DataCompleteness.COMPLETE,
                            War.abandoned_at.is_(None),
                            PlayerWarStatistic.selected.is_(True),
                        )
                        .distinct()
                    )
                ).all()
            )
            names = (
                dict(
                    (
                        await session.execute(
                            select(Player.player_tag, Player.current_name).where(
                                Player.player_tag.in_(tags)
                            )
                        )
                    ).all()
                )
                if tags
                else {}
            )
            recommendations = [
                (
                    tag,
                    await RecommendationService(session).for_player(clan, tag, persist=False),
                )
                for tag in tags
            ]
        recommended = [(tag, result) for tag, result in recommendations if result.recommended]
        lines = [f"⚠️ Рекомендации: {clan.clan_name}", ""]
        if not recommended:
            lines.append("Сейчас нет игроков, достигших настроенного порога.")
        for tag, result in recommended:
            lines.extend(
                (
                    f"• {names.get(tag) or tag} ({tag})",
                    f"  Пропущено: {result.missed_attacks}; плохих: {result.bad_attacks}; всего проблем: {result.combined_issues}",
                )
            )
            lines.extend(
                f"  КВ #{war.war_id}: пропущено {war.missed_attacks}, плохих {war.bad_attacks}"
                for war in result.considered_wars
            )
        lines.append("\nЭто только рекомендация для рассмотрения. Автоматического исключения нет.")
        return "\n".join(lines)

    async def status_screen(self, telegram_user_id: int) -> str:
        clans = await self.accessible_clans(telegram_user_id)
        clan_ids = [item[0] for item in clans]
        async with self.factory() as session:
            discovery_errors = (
                await session.scalar(
                    select(func.count())
                    .select_from(CWLDiscovery)
                    .where(
                        CWLDiscovery.clan_id.in_(clan_ids),
                        CWLDiscovery.last_error.is_not(None),
                        CWLDiscovery.status.not_in(("FOREIGN", "OWN_COMPLETE", "PLACEHOLDER")),
                    )
                )
                or 0
            )
            report_errors = (
                await session.scalar(
                    select(func.count())
                    .select_from(CWLWar)
                    .where(CWLWar.clan_id.in_(clan_ids), CWLWar.report_error.is_not(None))
                )
                or 0
            )
            active = (
                int(
                    await session.scalar(
                        select(func.count())
                        .select_from(War)
                        .where(
                            War.clan_id.in_(clan_ids),
                            War.state.in_(("preparation", "inWar")),
                            War.abandoned_at.is_(None),
                        )
                    )
                    or 0
                )
                if clan_ids
                else 0
            )
            rows = (
                (
                    await session.execute(
                        select(
                            Clan,
                        )
                        .where(Clan.id.in_(clan_ids))
                        .order_by(Clan.clan_name)
                    )
                )
                .scalars()
                .all()
                if clan_ids
                else []
            )
            backlog, oldest = (
                (
                    await session.execute(
                        select(func.count(), func.min(OutboxMessage.created_at)).where(
                            OutboxMessage.clan_id.in_(clan_ids),
                            OutboxMessage.status.in_(
                                ("PENDING", "SENDING", "FAILED_RETRYABLE", "BLOCKED")
                            ),
                        )
                    )
                ).one()
                if clan_ids
                else (0, None)
            )
        states = [health_state(clan) for clan in rows]
        api_state = (
            "ERROR"
            if not states or all(value == "ERROR" for value in states)
            else "OK"
            if all(value == "OK" for value in states)
            else "DEGRADED"
        )
        if discovery_errors and api_state == "OK":
            api_state = "DEGRADED"
        sync_text = "\n\n".join(
            f"🏰 {clan.clan_name} · {state_label(health_state(clan))}\n"
            f"Последняя попытка: {date_text(clan.last_api_attempt_at, clan.timezone)}\n"
            f"КВ: {date_text(clan.last_normal_success_at, clan.timezone)}\n"
            f"CWL: {date_text(clan.last_cwl_success_at, clan.timezone)}"
            + (
                f"\nПоследняя ошибка (история): {clan.last_api_error_category} · {clan.last_api_error_summary}"
                if clan.last_api_error_at
                else ""
            )
            for clan in rows
        )
        return (
            f"🩺 Состояние бота\n\n✅ Бот отвечает\n✅ База данных доступна\nClash API: {state_label(api_state)}\n\n"
            f"🏰 Отслеживание\nДоступных кланов: {len(clans)}\nАктивных войн: {active}\n"
            f"Ошибок поиска CWL: {discovery_errors}\nОшибок отчётов: {report_errors}\n\n"
            f"📨 Очередь доставки\nОжидают: {backlog or 0}\nСамое старое задание: {date_text(oldest)}\n\n"
            f"🕒 Обновления кланов\n{sync_text or 'Синхронизаций ещё не было.'}"
        )

    @staticmethod
    async def _user(session, telegram_user_id: int) -> AdminUser | None:
        return await session.scalar(
            select(AdminUser).where(
                AdminUser.telegram_user_id == telegram_user_id, AdminUser.is_active.is_(True)
            )
        )

    @classmethod
    async def _authorized_clan(cls, session, telegram_user_id: int, tag: str) -> Clan | None:
        clan = await session.scalar(select(Clan).where(Clan.clan_tag == tag))
        user = await cls._user(session, telegram_user_id)
        if (
            not clan
            or not user
            or not await AuthorizationService(session).can_access_clan(user, clan.id)
        ):
            return None
        return clan

    @staticmethod
    async def _active_war(session, clan_id: int) -> War | None:
        return await session.scalar(
            select(War)
            .where(
                War.clan_id == clan_id,
                War.state.in_(("preparation", "inWar")),
                War.abandoned_at.is_(None),
            )
            .order_by(War.updated_at.desc())
        )
