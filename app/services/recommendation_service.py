from __future__ import annotations

import hashlib
import json
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import DataCompleteness, ParticipatingWar, RecommendationResult, make_recommendation
from app.models import Clan, PlayerWarStatistic, Recommendation, War

logger = logging.getLogger(__name__)


class RecommendationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def for_player(
        self, clan: Clan, player_tag: str, *, persist: bool = True
    ) -> RecommendationResult:
        minimum_wars = max(3, min(10, int(clan.settings.get("minimum_participating_wars", 3))))
        rows = (
            await self.session.execute(
                select(War, PlayerWarStatistic)
                .join(PlayerWarStatistic, PlayerWarStatistic.war_id == War.id)
                .where(
                    War.clan_id == clan.id,
                    War.state == "warEnded",
                    War.data_completeness == DataCompleteness.COMPLETE,
                    War.abandoned_at.is_(None),
                    PlayerWarStatistic.player_tag == player_tag,
                    PlayerWarStatistic.selected.is_(True),
                )
                .order_by(War.end_time.desc())
                .limit(minimum_wars)
            )
        ).all()
        wars = [
            ParticipatingWar(
                war.id,
                int(war.end_time.timestamp()) if war.end_time else 0,
                stat.missed_attacks,
                stat.bad_attacks,
            )
            for war, stat in rows
        ]
        result = make_recommendation(
            wars,
            minimum_wars,
            int(clan.settings.get("minimum_combined_issues", 2)),
        )
        analysis_payload = {
            "war_ids": [war.war_id for war in result.considered_wars],
            "minimum_wars": minimum_wars,
            "minimum_issues": int(clan.settings.get("minimum_combined_issues", 2)),
            "missed": result.missed_attacks,
            "bad": result.bad_attacks,
        }
        analysis_key = hashlib.sha256(
            json.dumps(analysis_payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if persist:
            persisted = await self.session.scalar(
                select(Recommendation).where(
                    Recommendation.clan_id == clan.id,
                    Recommendation.player_tag == player_tag,
                    Recommendation.analysis_key == analysis_key,
                )
            )
            if persisted is None:
                self.session.add(
                    Recommendation(
                        clan_id=clan.id,
                        player_tag=player_tag,
                        analysis_key=analysis_key,
                        recommended=result.recommended,
                        reason=result.reason,
                        participating_wars=result.participating_wars,
                        missed_attacks=result.missed_attacks,
                        bad_attacks=result.bad_attacks,
                        combined_issues=result.combined_issues,
                        considered_war_ids=analysis_payload["war_ids"],
                    )
                )
        logger.info(
            "recommendation_evaluated",
            extra={
                "clan_id": clan.id,
                "participating_wars": result.participating_wars,
                "recommended": result.recommended,
            },
        )
        return result
