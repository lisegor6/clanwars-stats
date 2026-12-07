"""On-demand attention summary. SELECTs only; no polling, analytics or delivery."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import (
    AdminUser,
    Attack,
    Clan,
    ClanAdmin,
    CWLAttack,
    CWLDiscovery,
    CWLSeason,
    CWLWar,
    OutboxDelivery,
    OutboxMessage,
    War,
)
from app.services.health_service import health_state
from app.village.models import (
    VillageAccount,
    VillageLink,
    VillageObservation,
    VillageProfileJob,
    VillageProfileState,
    VillageSectionState,
)
from app.village.ownership import lock_scope, owned
from app.village.security import PersonalCallbacks, PrivateActor


@dataclass(frozen=True)
class AttentionItem:
    category: str
    priority: int  # 0 urgent, 1 needs action, 2 informational
    title: str
    detail: str
    button: str
    target: str
    deadline: datetime | None = None


@dataclass(frozen=True)
class AttentionSummary:
    checked_at: datetime
    clan_count: int
    account_count: int
    items: tuple[AttentionItem, ...]
    limited: bool = False


def short_name(value: str) -> str:
    return " ".join(value.split())[:48]


def war_attention(
    *,
    name: str,
    kind: str,
    state: str,
    end: datetime | None,
    start: datetime | None,
    snapshot: datetime | None,
    complete: bool,
    expected: int,
    actual: int,
    now: datetime,
    stale_seconds: int,
    target: str,
) -> AttentionItem | None:
    """Only fresh complete observations support a precise remaining-attack count."""
    if state not in {"preparation", "inWar"}:
        return None
    title = f"{kind} · {short_name(name)}"
    fresh = snapshot is not None and 0 <= (now - snapshot).total_seconds() <= stale_seconds
    if end is not None and end <= now:
        return AttentionItem(
            "data",
            1,
            title,
            "Время войны истекло. Итог ещё не подтверждён.",
            "Посмотреть войну",
            target,
            end,
        )
    if state == "preparation":
        remaining = max(0, int((start - now).total_seconds() // 60)) if start else None
        detail = (
            f"Подготовка · до старта {remaining // 60} ч {remaining % 60} мин."
            if remaining is not None and start > now
            else "Подготовка · время старта требует уточнения."
        )
        if not fresh:
            detail += "\nСнимок устарел или его дата неизвестна."
        return AttentionItem("wars", 2, title, detail, "Открыть состав", target, start)
    if not fresh or not complete or expected <= 0 or actual > expected:
        return AttentionItem(
            "data",
            1,
            title,
            "Война идёт, но данные неполные или устарели.\nТочное число оставшихся атак неизвестно.",
            "Проверить войну",
            target,
            end,
        )
    remaining_attacks = max(0, expected - actual)
    if not remaining_attacks:
        return None
    minutes = max(0, int((end - now).total_seconds() // 60)) if end else None
    time_label = (
        f"До конца {minutes // 60} ч {minutes % 60} мин."
        if minutes is not None
        else "Время окончания неизвестно."
    )
    urgent = end is not None and end - now <= timedelta(hours=6)
    return AttentionItem(
        "wars",
        0 if urgent else 1,
        title,
        f"Осталось атак: {remaining_attacks} из {expected}.\n{time_label}",
        "Посмотреть атаки",
        target,
        end,
    )


class AttentionService:
    def __init__(
        self,
        factory: async_sessionmaker,
        personal: PersonalCallbacks | None = None,
        *,
        profile_enabled: bool = True,
        profile_interval: int = 21600,
    ) -> None:
        self.factory = factory
        self.personal = personal
        self.profile_enabled = profile_enabled
        self.profile_interval = profile_interval

    @asynccontextmanager
    async def view(self, actor: PrivateActor) -> AsyncIterator[AttentionSummary]:
        actor.require()
        async with asyncio.timeout(20), self.factory() as session, session.begin():
            await session.execute(text("SET TRANSACTION READ ONLY"))
            await session.execute(text("SET LOCAL statement_timeout = '8s'"))
            # Same actor gate as link/unlink; retain it through rendering/sending.
            if self.personal:
                await lock_scope(session, f"actor:{actor.user_id}")
            now = datetime.now(UTC)
            user = await session.scalar(
                select(AdminUser).where(
                    AdminUser.telegram_user_id == actor.user_id, AdminUser.is_active.is_(True)
                )
            )
            clans: list[Clan] = []
            if user:
                query = select(Clan).where(Clan.enabled.is_(True))
                if not user.is_global_operator:
                    query = query.where(
                        Clan.id.in_(
                            select(ClanAdmin.clan_id).where(ClanAdmin.admin_user_id == user.id)
                        )
                    )
                clans = list((await session.scalars(query.order_by(Clan.id).limit(201))).all())
            limited = len(clans) > 200
            clans = clans[:200]
            items: list[AttentionItem] = []
            for clan in clans:
                items.extend(await self._clan(session, actor.user_id, clan, now))
            count = 0
            if self.personal:
                accounts = (
                    await session.execute(
                        select(VillageLink, VillageAccount)
                        .join(VillageAccount, VillageAccount.id == VillageLink.account_id)
                        .where(
                            VillageLink.telegram_user_id == actor.user_id,
                            VillageLink.unlinked_at.is_(None),
                        )
                        .order_by(VillageLink.id)
                        .limit(201)
                    )
                ).all()
                limited |= len(accounts) > 200
                count = min(200, len(accounts))
                for link, account in accounts[:200]:
                    items.extend(await self._account(session, actor, link, account, now))
            items.sort(
                key=lambda item: (
                    item.priority,
                    item.deadline or datetime.max.replace(tzinfo=UTC),
                    item.title,
                    item.detail,
                )
            )
            yield AttentionSummary(now, len(clans), count, tuple(items), limited)

    async def _clan(
        self, session: AsyncSession, actor: int, clan: Clan, now: datetime
    ) -> list[AttentionItem]:
        items: list[AttentionItem] = []
        name = short_name(clan.clan_name)
        stale = max(300, int(clan.settings.get("polling_interval_seconds", 120)) * 3)
        if health_state(clan) != "OK":
            items.append(
                AttentionItem(
                    "data",
                    1,
                    f"Связь с игрой · {name}",
                    "У клана есть ошибки API или давно не было успешного опроса.\nСостояние войны может быть неактуальным.",
                    "Проверить связь",
                    "nav:status",
                )
            )
        war = await session.scalar(
            select(War).where(War.clan_id == clan.id).order_by(War.id.desc()).limit(1)
        )
        if war and war.abandoned_at is None:
            actual = (
                await session.scalar(
                    select(func.count()).select_from(Attack).where(Attack.war_id == war.id)
                )
                or 0
            )
            item = war_attention(
                name=name,
                kind="⚔️ КВ",
                state=war.state,
                end=war.end_time,
                start=war.start_time,
                snapshot=war.last_snapshot_at,
                complete=war.data_completeness == "COMPLETE",
                expected=war.team_size * war.expected_attacks,
                actual=actual,
                now=now,
                stale_seconds=stale,
                target=f"wr1:{actor}:{clan.id}:{war.id}:all:0:0",
            )
            if item:
                items.append(item)
        season = await session.scalar(
            select(CWLSeason)
            .where(CWLSeason.clan_id == clan.id)
            .order_by(CWLSeason.season.desc(), CWLSeason.id.desc())
            .limit(1)
        )
        if season:
            wars = (
                await session.scalars(
                    select(CWLWar)
                    .where(
                        CWLWar.clan_id == clan.id,
                        CWLWar.cwl_season_id == season.id,
                        or_(
                            CWLWar.state.in_(("preparation", "inWar")),
                            CWLWar.report_error.is_not(None),
                        ),
                    )
                    .order_by(CWLWar.round_index)
                    .limit(30)
                )
            ).all()
            for day in wars:
                target = f"cw1:{actor}:{clan.id}:{season.id}:day:0:{day.id}"
                actual = (
                    await session.scalar(
                        select(func.count())
                        .select_from(CWLAttack)
                        .where(CWLAttack.cwl_war_id == day.id)
                    )
                    or 0
                )
                item = war_attention(
                    name=name,
                    kind=f"🏆 CWL · день {day.round_index}",
                    state=day.state,
                    end=day.end_time,
                    start=day.start_time,
                    snapshot=day.last_snapshot_at,
                    complete=day.data_completeness == "COMPLETE",
                    expected=day.team_size,
                    actual=actual,
                    now=now,
                    stale_seconds=stale,
                    target=target,
                )
                if item:
                    items.append(item)
                if day.report_error:
                    items.append(
                        AttentionItem(
                            "delivery",
                            1,
                            f"Отчёт CWL · {name}",
                            f"День {day.round_index}: отчёт не удалось подготовить.",
                            "Открыть день CWL",
                            target,
                        )
                    )
            errors = (
                await session.scalar(
                    select(func.count())
                    .select_from(CWLDiscovery)
                    .where(
                        CWLDiscovery.clan_id == clan.id,
                        CWLDiscovery.season == season.season,
                        CWLDiscovery.last_error.is_not(None),
                        CWLDiscovery.status.not_in(("FOREIGN", "OWN_COMPLETE", "PLACEHOLDER")),
                    )
                )
                or 0
            )
            if errors:
                items.append(
                    AttentionItem(
                        "data",
                        1,
                        f"Данные CWL · {name}",
                        f"Есть неуточнённые задания сезона: {errors}.\nПодробности ошибок — в обзоре CWL.",
                        "Открыть CWL",
                        f"cw1:{actor}:{clan.id}:{season.id}:overview:0:0",
                    )
                )
        failed_recipients = select(OutboxDelivery.outbox_message_id).where(
            OutboxDelivery.status.in_(("FAILED", "FAILED_RETRYABLE", "BLOCKED", "DEAD"))
        )
        problems = (
            await session.scalar(
                select(func.count())
                .select_from(OutboxMessage)
                .where(
                    OutboxMessage.clan_id == clan.id,
                    OutboxMessage.kind == "NORMAL_REPORT",
                    OutboxMessage.status.not_in(("CANCELLED", "EXPIRED")),
                    or_(
                        OutboxMessage.id.in_(failed_recipients),
                        OutboxMessage.status.in_(("FAILED", "FAILED_RETRYABLE", "BLOCKED", "DEAD")),
                        (
                            OutboxMessage.status.in_(("PENDING", "SENDING", "PARTIALLY_SENT"))
                            & (OutboxMessage.created_at < now - timedelta(minutes=15))
                        ),
                    ),
                )
            )
            or 0
        )
        if problems:
            items.append(
                AttentionItem(
                    "delivery",
                    1,
                    f"Доставка отчётов · {name}",
                    f"Отчётов с ошибками или ожиданием более 15 минут: {problems}.\nПовторная отправка сама от просмотра не запускается.",
                    "Посмотреть отчёты",
                    f"view:reports:{clan.id}",
                )
            )
        return items

    async def _account(
        self,
        session: AsyncSession,
        actor: PrivateActor,
        link: VillageLink,
        account: VillageAccount,
        now: datetime,
    ) -> list[AttentionItem]:
        assert self.personal is not None
        items: list[AttentionItem] = []
        target = self.personal.issue(actor, owned(link, account), "h", "view", int(now.timestamp()))
        count = (
            await session.scalar(
                select(func.count())
                .select_from(VillageObservation)
                .where(VillageObservation.account_id == account.id)
            )
            or 0
        )
        # Inspect per-section dates: a recent partial or late import must not make
        # older buildings appear current. API time is never an export timestamp.
        sections = dict(
            (
                await session.execute(
                    select(VillageSectionState.section, VillageSectionState.source_at).where(
                        VillageSectionState.account_id == account.id,
                        VillageSectionState.section.in_(
                            ("buildings", "traps", "buildings2", "traps2")
                        ),
                    )
                )
            ).all()
        )
        if not count:
            detail = (
                "Игровой экспорт ещё не сохранён.\nОткройте аккаунт → «Импорт JSON» → «Сохранить»."
            )
        elif len(sections) < 4 or any(value is None for value in sections.values()):
            detail = "Экспорт зданий или ловушек неполный либо без даты.\nСохраните полный свежий JSON из игры."
        elif min(sections.values()) < now - timedelta(days=7):
            days = max(0, (now - min(sections.values())).days)
            detail = f"Данные зданий или ловушек не обновлялись {days} дн.\nПорог напоминания на этом экране — 7 дней. Нужен свежий JSON."
        else:
            detail = ""
        if detail:
            items.append(
                AttentionItem(
                    "data",
                    1,
                    f"📈 Деревня · {account.player_tag}",
                    detail,
                    "Открыть аккаунт",
                    target,
                )
            )
        if self.profile_enabled:
            profile = await session.get(VillageProfileState, account.id)
            job = await session.get(VillageProfileJob, link.id)
            if job and job.generation == link.generation and job.last_error:
                items.append(
                    AttentionItem(
                        "data",
                        1,
                        f"Профиль API · {account.player_tag}",
                        "Последнее обновление профиля не удалось.\nСохранённые данные остаются доступны.",
                        "Проверить профиль",
                        target,
                    )
                )
            elif profile is None or (now - profile.checked_at).total_seconds() > max(
                86400, self.profile_interval * 2
            ):
                items.append(
                    AttentionItem(
                        "data",
                        2,
                        f"Профиль API · {account.player_tag}",
                        "Свежего успешного обновления профиля нет.\nСтатус и дата доступны в «Данные и API».",
                        "Открыть аккаунт",
                        target,
                    )
                )
        return items
