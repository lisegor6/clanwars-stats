from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.war_validation import final_snapshot_complete, validate_war
from app.domain import DataCompleteness
from app.models import ApiSnapshot, Attack, Clan, Player, War, WarMember

logger = logging.getLogger(__name__)


class WarPayloadSource(StrEnum):
    NORMAL_CURRENT_WAR = "NORMAL_CURRENT_WAR"
    CWL_WAR = "CWL_WAR"


def analytics_settings_snapshot(clan: Clan) -> dict[str, Any]:
    return {
        "bad_attack_percentage_threshold": clan.settings.get("bad_attack_percentage_threshold", 50),
        "bad_attack_stars_threshold": clan.settings.get("bad_attack_stars_threshold", 1),
        "bad_attack_operator": clan.settings.get("bad_attack_operator", "AND"),
        "settings_version": 1,
        "provenance": "observed",
    }


def parse_coc_time(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.strptime(value, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=UTC)


def normal_war_identity(
    clan_tag: str,
    opponent_tag: str,
    preparation_time: str | None,
    start_time: str | None,
    team_size: int,
) -> str:
    source = "|".join(
        (
            clan_tag.upper(),
            opponent_tag.upper(),
            preparation_time or "",
            start_time or "",
            str(team_size),
        )
    )
    return hashlib.sha256(source.encode()).hexdigest()


class WarSyncService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def sync_normal_war(
        self,
        clan: Clan,
        payload: dict[str, Any],
        preferences: dict[str, str] | None = None,
        *,
        source: WarPayloadSource,
    ) -> War | None:
        if source is not WarPayloadSource.NORMAL_CURRENT_WAR:
            raise ValueError("CWL payload cannot enter the normal-war pipeline")
        # Serialize compatible identity reconciliation per clan, including missing times.
        await self.session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": clan.id})
        if payload.get("state") not in {"notInWar", "preparation", "inWar", "warEnded"}:
            raise ValueError("Unsupported current-war state")
        if payload.get("state") == "notInWar":
            await self._abandon_missing_active_war(clan)
            return None
        complete_roster = validate_war(payload)
        own = payload.get("clan") or {}
        opponent = payload.get("opponent") or {}
        if not own.get("tag") or not opponent.get("tag"):
            raise ValueError("War response misses clan/opponent tags")
        if own["tag"] != clan.clan_tag:
            raise ValueError("Current-war response is not from the configured clan perspective")
        identity = normal_war_identity(
            clan.clan_tag,
            opponent["tag"],
            payload.get("preparationStartTime"),
            payload.get("startTime"),
            int(payload.get("teamSize", 0)),
        )
        war = await self.session.scalar(select(War).where(War.external_war_id == identity))
        candidates: list[War] = []
        # API times can arrive late. Match an existing active war with the same sides/size
        # before creating a new composite identity; retain its original identity forever.
        if war is None:
            candidates = list(
                (
                    await self.session.scalars(
                        select(War).where(
                            War.clan_id == clan.id,
                            War.opponent_tag == opponent["tag"],
                            War.team_size == int(payload.get("teamSize", 0)),
                            War.state.in_(("preparation", "inWar")),
                            War.abandoned_at.is_(None),
                        )
                    )
                ).all()
            )
            incoming_times = tuple(
                parse_coc_time(payload.get(key))
                for key in ("preparationStartTime", "startTime", "endTime")
            )
            compatible = []
            for candidate in candidates:
                known = (candidate.preparation_start_time, candidate.start_time, candidate.end_time)
                conflict = any(
                    a and b and a != b for a, b in zip(known, incoming_times, strict=True)
                )
                evidence = any(
                    a and b and a == b for a, b in zip(known, incoming_times, strict=True)
                )
                missing = any(
                    a is None or b is None for a, b in zip(known, incoming_times, strict=True)
                )
                recent = (
                    candidate.created_at
                    and (datetime.now(UTC) - candidate.created_at).total_seconds() < 3 * 86400
                )
                if not conflict and missing and (evidence or recent):
                    compatible.append(candidate)
            if len(compatible) == 1:
                war = compatible[0]
        if war is None:
            observed_late = payload.get("state") != "preparation"
            war = War(
                clan_id=clan.id,
                external_war_id=identity,
                clan_tag=own["tag"],
                clan_name=own.get("name", clan.clan_name),
                opponent_tag=opponent["tag"],
                opponent_name=opponent.get("name", "Unknown"),
                team_size=int(payload.get("teamSize", 0)),
                expected_attacks=int(payload.get("attacksPerMember") or 2),
                state=payload["state"],
                preparation_start_time=parse_coc_time(payload.get("preparationStartTime")),
                start_time=parse_coc_time(payload.get("startTime")),
                end_time=parse_coc_time(payload.get("endTime")),
                data_completeness=DataCompleteness.COMPLETE
                if complete_roster and not observed_late
                else DataCompleteness.PARTIAL,
                raw_snapshot=payload,
                observed_at=datetime.now(UTC),
                analytics_settings_snapshot=analytics_settings_snapshot(clan),
                not_in_war_count=0,
                observed_from=payload["state"],
            )
            self.session.add(war)
            for old in candidates:
                old.abandoned_at = datetime.now(UTC)
                old.data_completeness = DataCompleteness.PARTIAL
                old.diagnostic = "Superseded by a distinct war identity."
            await self.session.flush()
            logger.info("war_detected", extra={"clan_id": clan.id, "war_id": war.id})
        else:
            previous_state = war.state
            order = {"preparation": 0, "inWar": 1, "warEnded": 2}
            if order.get(previous_state, -1) > order[payload["state"]]:
                war.diagnostic = (
                    "Stale lifecycle snapshot ignored; saved final/active data retained."
                )
                return war
            war.state = payload["state"]
            for field, key in (
                ("preparation_start_time", "preparationStartTime"),
                ("start_time", "startTime"),
                ("end_time", "endTime"),
            ):
                incoming = parse_coc_time(payload.get(key))
                if incoming is not None:
                    setattr(war, field, incoming)
            war.expected_attacks = int(payload.get("attacksPerMember") or war.expected_attacks)
            war.raw_snapshot = payload
            if war.abandoned_at is not None:
                war.abandoned_at = None
                war.data_completeness = DataCompleteness.PARTIAL
                logger.info("war_recovered", extra={"clan_id": clan.id, "war_id": war.id})
            war.not_in_war_count = 0
            war.last_not_in_war_at = None
            if war.analytics_settings_snapshot is None:
                war.analytics_settings_snapshot = analytics_settings_snapshot(clan)
            if previous_state != war.state:
                logger.info(
                    "war_state_changed",
                    extra={"clan_id": clan.id, "war_id": war.id, "state": war.state},
                )
        await self._store_snapshot(war, payload)
        war.last_snapshot_at = datetime.now(UTC)
        if not complete_roster:
            war.data_completeness = DataCompleteness.PARTIAL
            war.diagnostic = "Roster incomplete; absence is not verified."
        elif final_snapshot_complete(payload):
            war.data_completeness = DataCompleteness.COMPLETE
            war.diagnostic = "Final complete roster reconciles both cumulative attack counters."
        new_attacks = await self._upsert_members_and_attacks(war, own, opponent, preferences or {})
        saved_attacks = (
            await self.session.scalar(
                select(func.count()).select_from(Attack).where(Attack.war_id == war.id)
            )
            or 0
        )
        observed_attacks = sum(len(member.get("attacks", [])) for member in own["members"])
        if saved_attacks > observed_attacks:
            war.data_completeness = DataCompleteness.PARTIAL
            war.diagnostic = (
                "Snapshot omits previously observed attacks; historical evidence retained."
            )
        if new_attacks:
            logger.info(
                "war_new_attacks",
                extra={"clan_id": clan.id, "war_id": war.id, "count": new_attacks},
            )
        return war

    async def _abandon_missing_active_war(self, clan: Clan) -> None:
        active = await self.session.scalar(
            select(War)
            .where(
                War.clan_id == clan.id,
                War.state.in_(("preparation", "inWar")),
                War.abandoned_at.is_(None),
            )
            .order_by(War.updated_at.desc())
        )
        if active:
            active.not_in_war_count += 1
            active.last_not_in_war_at = datetime.now(UTC)
            if active.not_in_war_count >= 2:
                active.data_completeness = DataCompleteness.PARTIAL
                active.abandoned_at = datetime.now(UTC)
                logger.info(
                    "war_abandoned",
                    extra={"clan_id": clan.id, "war_id": active.id},
                )

    async def _store_snapshot(self, war: War, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        exists = await self.session.scalar(
            select(ApiSnapshot.id).where(
                ApiSnapshot.war_id == war.id, ApiSnapshot.payload_hash == digest
            )
        )
        if not exists:
            self.session.add(ApiSnapshot(war_id=war.id, payload_hash=digest, payload=payload))

    async def _upsert_members_and_attacks(
        self, war: War, own: dict[str, Any], opponent: dict[str, Any], preferences: dict[str, str]
    ) -> int:
        new_attacks = 0
        defender_th = {
            member.get("tag"): member.get("townhallLevel") for member in opponent.get("members", [])
        }
        for member in own.get("members", []):
            tag = member["tag"]
            stored = await self.session.scalar(
                select(WarMember).where(WarMember.war_id == war.id, WarMember.player_tag == tag)
            )
            if stored is None:
                stored = WarMember(
                    war_id=war.id,
                    player_tag=tag,
                    player_name=member.get("name", tag),
                    town_hall=member.get("townhallLevel"),
                    map_position=member.get("mapPosition"),
                    selected_for_war=True,
                    war_preference_at_sync=preferences.get(tag),
                )
                self.session.add(stored)
            player = await self.session.scalar(select(Player).where(Player.player_tag == tag))
            if player is None:
                self.session.add(Player(player_tag=tag, current_name=member.get("name", tag)))
            else:
                player.current_name = member.get("name", player.current_name)
            for attack in member.get("attacks", []):
                order = int(attack["order"])
                stored_attack = await self.session.scalar(
                    select(Attack).where(
                        Attack.war_id == war.id,
                        Attack.attacker_tag == tag,
                        Attack.attack_order == order,
                    )
                )
                if stored_attack is None:
                    new_attacks += 1
                    self.session.add(
                        Attack(
                            war_id=war.id,
                            attacker_tag=tag,
                            defender_tag=attack["defenderTag"],
                            attack_order=order,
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
        return new_attacks
