from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.war_validation import validate_war
from app.models import Clan, CWLAttack, CWLSeason, CWLWar, CWLWarMember
from app.services.war_sync_service import parse_coc_time


def cwl_perspective(
    clan_tag: str, payload: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return configured-clan and opposing side, or None for an unrelated match."""
    left, right = payload.get("clan") or {}, payload.get("opponent") or {}
    if left.get("tag") == clan_tag:
        return left, right
    if right.get("tag") == clan_tag:
        return right, left
    return None


class CWLService:
    """Persists CWL separately; callers decide when to generate CWL reports."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def sync_war(
        self,
        clan: Clan,
        season_value: str,
        round_index: int,
        war_tag: str,
        payload: dict[str, Any],
        *,
        group_state: str | None = None,
    ) -> CWLWar | None:
        # A CWL group lists every match. Do not create a season, perspective, roster,
        # attack, or report unless this configured clan is actually one of the sides.
        complete = validate_war(payload, cwl=True)
        if payload["state"] == "warEnded":
            # A full roster is not evidence that omitted attack arrays mean zero.
            complete = (
                complete
                and bool(payload.get("startTime") and payload.get("endTime"))
                and all(
                    isinstance(payload[key].get("attacks"), int)
                    and not isinstance(payload[key].get("attacks"), bool)
                    for key in ("clan", "opponent")
                )
            )
        sides = cwl_perspective(clan.clan_tag, payload)
        if sides is None:
            return None
        own, opponent = sides
        season = await self.session.scalar(
            select(CWLSeason).where(CWLSeason.clan_id == clan.id, CWLSeason.season == season_value)
        )
        if season is None:
            season = CWLSeason(clan_id=clan.id, season=season_value, state="unknown")
            self.session.add(season)
            await self.session.flush()
        if group_state is not None:
            season.state = group_state
        war = await self.session.scalar(
            select(CWLWar).where(CWLWar.clan_id == clan.id, CWLWar.war_tag == war_tag)
        )
        if war is None:
            war = CWLWar(
                cwl_season_id=season.id,
                clan_id=clan.id,
                war_tag=war_tag,
                round_index=round_index,
                state=payload["state"],
                team_size=int(payload.get("teamSize", 0)),
                start_time=parse_coc_time(payload.get("startTime")),
                end_time=parse_coc_time(payload.get("endTime")),
                raw_snapshot=payload,
            )
            self.session.add(war)
            await self.session.flush()
        else:
            ranks = {"preparation": 0, "inWar": 1, "warEnded": 2}
            if ranks.get(payload["state"], -1) < ranks.get(war.state, -1):
                war.diagnostic = "Ignored regressed lifecycle snapshot."
                return war
            start, end = (
                parse_coc_time(payload.get("startTime")),
                parse_coc_time(payload.get("endTime")),
            )
            if (
                war.cwl_season_id != season.id
                or war.round_index != round_index
                or war.team_size != int(payload.get("teamSize", 0))
                or any(
                    old and new and old != new
                    for old, new in ((war.start_time, start), (war.end_time, end))
                )
            ):
                war.diagnostic = "Ignored contradictory CWL identity/times."
                return war
            war.start_time = start or war.start_time
            war.end_time = end or war.end_time
            war.state, war.raw_snapshot = payload["state"], payload
        war.data_completeness = "COMPLETE" if complete else "PARTIAL"
        war.diagnostic = None
        war.last_snapshot_at = datetime.now(UTC)
        defender_th = {
            member.get("tag"): member.get("townhallLevel") for member in opponent.get("members", [])
        }
        for member in own.get("members", []):
            stored = await self.session.scalar(
                select(CWLWarMember).where(
                    CWLWarMember.cwl_war_id == war.id, CWLWarMember.player_tag == member["tag"]
                )
            )
            if stored is None:
                self.session.add(
                    CWLWarMember(
                        cwl_war_id=war.id,
                        player_tag=member["tag"],
                        player_name=member.get("name", member["tag"]),
                        town_hall=member.get("townhallLevel"),
                        map_position=member.get("mapPosition"),
                    )
                )
            for attack in member.get("attacks", []):
                stored_attack = await self.session.scalar(
                    select(CWLAttack).where(
                        CWLAttack.cwl_war_id == war.id,
                        CWLAttack.attacker_tag == member["tag"],
                        CWLAttack.attack_order == int(attack["order"]),
                    )
                )
                if stored_attack is None:
                    self.session.add(
                        CWLAttack(
                            cwl_war_id=war.id,
                            attacker_tag=member["tag"],
                            defender_tag=attack["defenderTag"],
                            attack_order=int(attack["order"]),
                            stars=int(attack["stars"]),
                            destruction_percentage=float(attack["destructionPercentage"]),
                            attacker_town_hall=member.get("townhallLevel"),
                            defender_town_hall=defender_th.get(attack["defenderTag"]),
                            raw_attack_data=attack,
                        )
                    )
                else:
                    stored_attack.defender_tag = attack["defenderTag"]
                    stored_attack.stars = int(attack["stars"])
                    stored_attack.destruction_percentage = float(attack["destructionPercentage"])
                    stored_attack.attacker_town_hall = member.get("townhallLevel")
                    stored_attack.defender_town_hall = defender_th.get(attack["defenderTag"])
                    stored_attack.raw_attack_data = attack
        await self.session.flush()
        retained = await self.session.scalar(
            select(func.count(CWLAttack.id)).where(CWLAttack.cwl_war_id == war.id)
        )
        incoming = sum(len(member.get("attacks", [])) for member in own.get("members", []))
        if (retained or 0) > incoming:
            war.data_completeness = "PARTIAL"
            war.diagnostic = "Snapshot omitted retained attacks."
        return war
