from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import AnalyticsSettings, AttackInput, BadAttackOperator, calculate_war_statistics
from app.models import Attack, Clan, PlayerWarStatistic, War, WarMember


class WarAnalyticsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def settings_for(war: War, clan: Clan) -> AnalyticsSettings:
        settings = war.analytics_settings_snapshot or clan.settings
        return AnalyticsSettings(
            percentage_threshold=float(settings.get("bad_attack_percentage_threshold", 50)),
            stars_threshold=int(settings.get("bad_attack_stars_threshold", 1)),
            operator=BadAttackOperator(settings.get("bad_attack_operator", "AND")),
        )

    async def rebuild_war(self, war: War, clan: Clan) -> None:
        """Rebuild deterministic derived statistics from stored member/attack rows."""
        await self.session.execute(
            delete(PlayerWarStatistic).where(PlayerWarStatistic.war_id == war.id)
        )
        attacks = list(
            (await self.session.scalars(select(Attack).where(Attack.war_id == war.id))).all()
        )
        by_attacker: dict[str, list[AttackInput]] = {}
        for attack in attacks:
            by_attacker.setdefault(attack.attacker_tag, []).append(
                AttackInput(
                    attack.attack_order,
                    attack.stars,
                    attack.destruction_percentage,
                    attack.defender_town_hall,
                )
            )
        for member in (
            await self.session.scalars(select(WarMember).where(WarMember.war_id == war.id))
        ).all():
            result = calculate_war_statistics(
                by_attacker.get(member.player_tag, ()),
                war.expected_attacks,
                self.settings_for(war, clan),
            )
            self.session.add(
                PlayerWarStatistic(
                    war_id=war.id,
                    player_tag=member.player_tag,
                    selected=member.selected_for_war,
                    actual_attacks=result.actual_attacks,
                    expected_attacks=result.expected_attacks,
                    missed_attacks=result.missed_attacks,
                    bad_attacks=result.bad_attacks,
                    total_stars=result.total_stars,
                    average_percentage=result.average_percentage,
                )
            )

    async def rebuild_clan(self, clan_id: int) -> int:
        clan = await self.session.get(Clan, clan_id)
        if clan is None:
            raise ValueError("Unknown clan")
        wars = (
            await self.session.scalars(
                select(War).where(War.clan_id == clan_id, War.state == "warEnded")
            )
        ).all()
        for war in wars:
            await self.rebuild_war(war, clan)
        return len(wars)
