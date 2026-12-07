"""Authorized, repeatable-read DTOs for War Room and CWL. No external adapters."""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.labels import state_label
from app.models import (
    AdminUser,
    Attack,
    Clan,
    CWLAttack,
    CWLDiscovery,
    CWLExcelReport,
    CWLSeason,
    CWLWar,
    CWLWarMember,
    War,
    WarMember,
)
from app.services.authorization_service import AuthorizationService
from app.services.cwl_service import cwl_perspective


@dataclass(frozen=True)
class CWLDayState:
    round_index: int
    war_id: int | None
    game_state: str
    discovery_states: tuple[str, ...]
    errors: tuple[str, ...]
    next_retry: datetime | None
    completeness: str
    report_state: str
    report_source_revision: str | None
    last_good_snapshot: datetime | None


@dataclass(frozen=True)
class Inspection:
    clan_id: int
    object_id: int
    title: str
    sections: dict[str, list[tuple[str, int]]]
    day_states: tuple[CWLDayState, ...] = ()
    war_state: str | None = None
    war_completeness: str | None = None


def short(value: Any, limit: int = 65) -> str:
    value = str(value).replace("\n", " ").replace("\r", " ")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def season_player_key(tag: str) -> int:
    # Stable across added participants/rounds, no viewing writes or raw tag in callbacks.
    return int.from_bytes(hashlib.sha256(tag.upper().encode()).digest()[:4], "big") or 1


def moment(value: datetime | None, timezone: str) -> str:
    return value.astimezone(ZoneInfo(timezone)).strftime("%d.%m %H:%M") if value else "неизвестно"


def freshness(value: datetime | None, polling_seconds: int = 120) -> str:
    if not value:
        return "⚠️ Свежесть неизвестна"
    minutes = max(0, int((datetime.now(UTC) - value).total_seconds() // 60))
    return f"Данные обновлены: {minutes} мин. назад" + (
        " · ⚠️ устарел" if minutes * 60 > max(300, polling_seconds * 3) else ""
    )


def bad_reason(attack: Attack, settings: dict) -> str | None:
    percent, stars = (
        settings.get("bad_attack_percentage_threshold", 50),
        settings.get("bad_attack_stars_threshold", 1),
    )
    operator = settings.get("bad_attack_operator", "AND")
    p, s = attack.destruction_percentage <= percent, attack.stars <= stars
    if (p and s) if operator == "AND" else (p or s):
        return f"{attack.stars}≤{stars} {operator} {attack.destruction_percentage:g}≤{percent} ({'да' if s else 'нет'}/{'да' if p else 'нет'})"
    return None


async def authorized(session: AsyncSession, actor: int, clan_id: int) -> Clan:
    user = await session.scalar(
        select(AdminUser).where(AdminUser.telegram_user_id == actor, AdminUser.is_active.is_(True))
    )
    clan = await session.get(Clan, clan_id)
    if (
        not user
        or not clan
        or not await AuthorizationService(session).can_access_clan(user, clan_id)
    ):
        raise PermissionError("Нет доступа к клану.")
    return clan


class WarRoomQueryService:
    def __init__(self, factory: async_sessionmaker) -> None:
        self.factory = factory

    async def read(
        self, actor: int, clan_id: int, war_id: int = 0, player_id: int = 0
    ) -> Inspection:
        async with self.factory() as session:
            await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            clan = await authorized(session, actor, clan_id)
            query = select(War).where(War.clan_id == clan_id)
            query = (
                query.where(War.id == war_id) if war_id else query.order_by(War.id.desc()).limit(1)
            )
            war = await session.scalar(query)
            if not war:
                if war_id:
                    raise PermissionError("Выбранная война недоступна.")
                return Inspection(
                    clan_id,
                    0,
                    f"⚔️ War Room · {short(clan.clan_name)}\nВойна ещё не наблюдалась.",
                    {
                        key: []
                        for key in ("all", "zero", "one", "remaining", "recent", "bad", "player")
                    },
                )
            members = list(
                (
                    await session.scalars(
                        select(WarMember)
                        .where(WarMember.war_id == war.id)
                        .order_by(WarMember.map_position, WarMember.player_tag)
                    )
                ).all()
            )
            attacks = list(
                (
                    await session.scalars(
                        select(Attack)
                        .where(Attack.war_id == war.id)
                        .order_by(Attack.attack_order.desc())
                    )
                ).all()
            )
            member_by_tag = {member.player_tag: member for member in members}
            by_tag: dict[str, list[Attack]] = {}
            for attack in attacks:
                by_tag.setdefault(attack.attacker_tag, []).append(attack)
            active = war.state != "warEnded"
            remaining_label = (
                "осталось"
                if active
                else "пропущено"
                if war.data_completeness == "COMPLETE"
                else "не наблюдалось"
            )
            target = war.start_time if war.state == "preparation" else war.end_time
            countdown = (
                "неизвестно"
                if not target
                else f"{max(0, int((target - datetime.now(UTC)).total_seconds() // 60))} мин."
            )
            expired = war.state == "inWar" and war.end_time and war.end_time <= datetime.now(UTC)
            rules = war.analytics_settings_snapshot or {}
            title = (
                f"🎯 Атаки и участники · {short(war.clan_name)}\n\n{war.clan_tag}\nПротивник: {short(war.opponent_name)} {war.opponent_tag}\n"
                f"{state_label(war.state)} · {war.team_size} участников · {war.expected_attacks} атак/игрок\n\n"
                f"Начало: {moment(war.start_time, clan.timezone)}; конец: {moment(war.end_time, clan.timezone)} ({clan.timezone})\n"
                f"{'Завершена' if war.state == 'warEnded' else 'До старта' if war.state == 'preparation' else 'До конца'}: {'финальные данные' if war.state == 'warEnded' else countdown}\n"
                f"Состав: {len(members)}/{war.team_size}; атаки: {len(attacks)}/{len(members) * war.expected_attacks}\n"
                f"0 атак: {sum(not by_tag.get(m.player_tag) for m in members)}; {'с пропущенными' if war.state == 'warEnded' and war.data_completeness == 'COMPLETE' else 'с ненаблюдавшимися' if war.state == 'warEnded' else 'с оставшимися'}: {sum(len(by_tag.get(m.player_tag, [])) < war.expected_attacks for m in members)}\n"
                f"\n{freshness(war.last_snapshot_at, int(clan.settings.get('polling_interval_seconds', 120)))}\nДанные: {state_label(war.data_completeness)}\n"
            )
            if expired:
                title += "⚠️ Время истекло; ожидаем итоговые данные.\n"
            if war.abandoned_at:
                title += "⚠️ Война перестала наблюдаться.\n"
            if war.data_completeness != "COMPLETE":
                title += "⚠️ Неполные данные; отсутствие атаки не подтверждено.\n"
            if rules.get("provenance") == "legacy_inferred":
                title += "⚠️ Исторические правила восстановлены приблизительно, не подтверждены.\n"
            sections: dict[str, list[tuple[str, int]]] = {
                key: [] for key in ("all", "zero", "one", "remaining", "recent", "bad", "player")
            }
            for member in members:
                actual = len(by_tag.get(member.player_tag, []))
                remaining = max(0, war.expected_attacks - actual)
                member_row = (
                    f"#{member.map_position or '?'} {short(member.player_name)} · TH{member.town_hall or '?'} · {actual}/{war.expected_attacks} · {remaining_label} {remaining}",
                    member.id,
                )
                sections["all"].append(member_row)
                if not actual:
                    sections["zero"].append(member_row)
                if remaining == 1:
                    sections["one"].append(member_row)
                if remaining:
                    sections["remaining"].append(member_row)
            for attack in attacks:
                member = member_by_tag.get(attack.attacker_tag)
                row = f"Атака #{attack.attack_order} · {short(member.player_name if member else attack.attacker_tag)}\n{attack.stars}⭐ · {attack.destruction_percentage:g}% → {attack.defender_tag} · TH{attack.defender_town_hall or '?'}"
                sections["recent"].append((row, member.id if member else 0))
                reason = bad_reason(attack, rules)
                if reason:
                    sections["bad"].append((row + "\n  " + reason, member.id if member else 0))
            if player_id:
                selected = next((member for member in members if member.id == player_id), None)
                if not selected:
                    raise PermissionError("Игрок не принадлежит выбранной войне.")
                sections["player"] = [
                    (
                        f"{selected.player_name}\n{selected.player_tag} · TH{selected.town_hall or '?'} · #{selected.map_position}\n"
                        + next(row for row, key in sections["all"] if key == player_id),
                        0,
                    )
                ]
                for attack in reversed(by_tag.get(selected.player_tag, [])):
                    reason = bad_reason(attack, rules)
                    sections["player"].append(
                        (
                            f"Атака #{attack.attack_order}: {attack.stars}⭐ · {attack.destruction_percentage:g}% → {attack.defender_tag} · TH{attack.defender_town_hall or '?'}\n"
                            + (reason or "Не плохая по сохранённым правилам."),
                            0,
                        )
                    )
            return Inspection(
                clan_id,
                war.id,
                title,
                sections,
                war_state=war.state,
                war_completeness=war.data_completeness,
            )


class CWLSeasonOverviewQueryService:
    def __init__(self, factory: async_sessionmaker) -> None:
        self.factory = factory

    async def read(
        self, actor: int, clan_id: int, season_id: int = 0, detail_id: int = 0
    ) -> Inspection:
        async with self.factory() as session:
            await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
            clan = await authorized(session, actor, clan_id)
            seasons = list(
                (
                    await session.scalars(
                        select(CWLSeason)
                        .where(CWLSeason.clan_id == clan_id)
                        .order_by(CWLSeason.season.desc())
                    )
                ).all()
            )
            season = (
                next((row for row in seasons if row.id == season_id), None)
                if season_id
                else (seasons[0] if seasons else None)
            )
            if not season:
                if season_id:
                    raise PermissionError("Сезон не принадлежит клану.")
                return Inspection(
                    clan_id,
                    0,
                    f"🏆 CWL · {short(clan.clan_name)}\nСохранённых сезонов пока нет.",
                    {
                        key: []
                        for key in (
                            "overview",
                            "participants",
                            "rounds",
                            "seasons",
                            "player",
                            "day",
                        )
                    },
                )
            wars = list(
                (
                    await session.scalars(
                        select(CWLWar)
                        .where(CWLWar.cwl_season_id == season.id, CWLWar.clan_id == clan_id)
                        .order_by(CWLWar.round_index)
                    )
                ).all()
            )
            ids = [war.id for war in wars]
            members = list(
                (
                    await session.scalars(
                        select(CWLWarMember).where(CWLWarMember.cwl_war_id.in_(ids))
                    )
                ).all()
            )
            attacks = list(
                (
                    await session.scalars(select(CWLAttack).where(CWLAttack.cwl_war_id.in_(ids)))
                ).all()
            )
            reports = list(
                (
                    await session.scalars(
                        select(CWLExcelReport).where(
                            CWLExcelReport.cwl_war_id.in_(ids), CWLExcelReport.clan_id == clan_id
                        )
                    )
                ).all()
            )
            discoveries = list(
                (
                    await session.scalars(
                        select(CWLDiscovery).where(
                            CWLDiscovery.clan_id == clan_id, CWLDiscovery.season == season.season
                        )
                    )
                ).all()
            )
            group = season.group_snapshot or {}
            rounds = group.get("rounds", [])
            round_count = max(len(rounds), max((war.round_index for war in wars), default=0))
            own_group: dict[str, Any] = next(
                (side for side in group.get("clans", []) if side.get("tag") == clan.clan_tag), {}
            )
            baseline = {
                member["tag"]: member.get("name", member["tag"])
                for member in own_group.get("members", [])
                if isinstance(member, dict) and member.get("tag")
            }
            for tag, fact in (season.participant_baseline or {}).items():
                baseline[tag] = fact.get("name", tag)
            for member in sorted(members, key=lambda member: member.cwl_war_id):
                baseline.setdefault(member.player_tag, member.player_name)
            selected = {(member.cwl_war_id, member.player_tag): member for member in members}
            attacked = {(attack.cwl_war_id, attack.attacker_tag) for attack in attacks}
            sections: dict[str, list[tuple[str, int]]] = {
                key: []
                for key in ("overview", "rounds", "participants", "seasons", "day", "player")
            }
            readiness: list[str] = []
            day_states: list[CWLDayState] = []
            for index in range(1, round_count + 1):
                war = next((war for war in wars if war.round_index == index), None)
                report = next(
                    (report for report in reports if war and report.cwl_war_id == war.id), None
                )
                candidates = [
                    d
                    for d in discoveries
                    if d.round_index == index and d.status not in {"FOREIGN", "PLACEHOLDER"}
                ]
                not_announced = bool(
                    index <= len(rounds)
                    and (
                        not rounds[index - 1].get("warTags")
                        or rounds[index - 1].get("warTags") == ["#0"]
                    )
                )
                status = "NOT_ANNOUNCED" if not_announced else "DISCOVERY_PENDING"
                opponent = "не найден"
                report_state = "NOT_CREATED"
                if war:
                    sides = cwl_perspective(clan.clan_tag, war.raw_snapshot or {})
                    opponent = (
                        short(sides[1].get("name", sides[1].get("tag", "?")))
                        if sides
                        else "неизвестен"
                    )
                    status = (
                        "ENDED_WAITING_REPORT" if war.state == "warEnded" else war.state.upper()
                    )
                    if war.report_error:
                        status = "REPORT_FAILED"
                        report_state = "FAILED"
                    elif report:
                        report_state = await inspection_integrity(report.file_path, report.checksum)
                        if report_state == "READY" and not report.source_revision:
                            report_state = "UNVERIFIED_SOURCE"
                        status = "REPORT_" + report_state
                    if war.data_completeness != "COMPLETE":
                        status += " / PARTIAL"
                errors = [d for d in candidates if d.last_error]
                if errors:
                    status += " / " + "; ".join(
                        f"{'FINAL_PARTIAL' if d.status == 'OWN_FINAL_PARTIAL' else 'API_RETRYABLE_ERROR' if war and d.war_tag == war.war_tag else 'DISCOVERY_UNCERTAINTY'}: {short(d.last_error)} (retry {moment(d.next_attempt_at, clan.timezone)})"
                        for d in errors
                    )
                readiness.append(status)
                retries = [d.next_attempt_at for d in candidates if d.next_attempt_at]
                day_states.append(
                    CWLDayState(
                        index,
                        war.id if war else None,
                        war.state if war else "unknown",
                        tuple(d.status for d in candidates),
                        tuple(d.last_error for d in errors if d.last_error),
                        min(retries) if retries else None,
                        war.data_completeness if war else "UNKNOWN",
                        report_state,
                        report.source_revision if report else None,
                        war.last_snapshot_at if war else None,
                    )
                )
                row = f"📅 День {index} · {opponent}\n{state_label(war.state if war else 'unknown')}\n{state_label(status)}"
                sections["overview"].append((row, war.id if war else 0))
                sections["rounds"].append((row, war.id if war else 0))
                if detail_id and war and detail_id == war.id:
                    sections["day"] = [
                        (
                            row
                            + f"\nНачало {moment(war.start_time, clan.timezone)}; конец {moment(war.end_time, clan.timezone)} ({clan.timezone})\n{freshness(war.last_snapshot_at, int(clan.settings.get('polling_interval_seconds', 120)))}\n{war.data_completeness}\n"
                            + (
                                f"Файл #{report.id}: {report.file_name}\nСоздан {moment(report.generated_at, clan.timezone)}; целостность (проверка ≤60с): {await inspection_integrity(report.file_path, report.checksum)}."
                                if report
                                else "Файл не создан."
                            )
                            + (f"\nОшибка: {war.report_error}" if war.report_error else "")
                            + (f"\nДиагностика: {war.diagnostic}" if war.diagnostic else "")
                            + "\n"
                            + "; ".join(
                                f"{d.status}; последняя ошибка {moment(d.last_error_at, clan.timezone)}; попытки {d.reconciliation_attempts}; deadline {moment(d.reconciliation_deadline, clan.timezone)}"
                                for d in candidates
                            ),
                            0,
                        )
                    ]
            key_counts = Counter(season_player_key(tag) for tag in baseline)
            for tag, name in sorted(baseline.items()):
                number = season_player_key(tag)
                unique_key = key_counts[number] == 1
                cells = []
                for index in range(1, round_count + 1):
                    war = next((war for war in wars if war.round_index == index), None)
                    if readiness[index - 1] == "NOT_ANNOUNCED":
                        cell = "—"
                    elif not war:
                        cell = "?"
                    elif (war.id, tag) in attacked:
                        cell = "✅"
                    elif (war.id, tag) in selected:
                        cell = (
                            "⌛"
                            if war.state != "warEnded"
                            else "○"
                            if war.data_completeness == "COMPLETE"
                            else "?"
                        )
                    else:
                        cell = "·" if war.data_completeness == "COMPLETE" else "?"
                    cells.append(f"{index}:{cell}")
                row = f"{short(name)} {tag}\n" + " ".join(cells)
                sections["participants"].append((row, number if unique_key else 0))
                if detail_id == number and unique_key:
                    sections["player"].append((f"{short(name, 128)} {tag}\n" + " ".join(cells), 0))
            sections["seasons"] = [
                (f"{row.season} · {state_label(row.state)}", row.id) for row in seasons
            ]
            title = (
                f"🏆 CWL · {short(clan.clan_name)}\n\n{clan.clan_tag}\nСезон: {season.season}\n{state_label(season.state)}\n\n"
                f"{freshness(season.last_group_success_at, int(clan.settings.get('polling_interval_seconds', 120)))}\nСобственных дней: {len(wars)}; завершено: {sum(w.state == 'warEnded' for w in wars)}; готово файлов: {sum(value.startswith('REPORT_READY') for value in readiness)}\n"
                f"Раундов: {round_count or 'неизвестно'}\n"
            )
            title += "\nℹ️ Состав включает сохранённых и наблюдавшихся участников; полнота не гарантирована. Проверка файлов: кэш ≤60с.\n"
            return Inspection(clan_id, season.id, title, sections, tuple(day_states))


from app.services.report_integrity import inspection_integrity
