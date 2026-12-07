from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.clash_client import ClashApiClient
from app.models import AdminUser, Clan, ClanAdmin
from app.services.authorization_service import AddClanOutcome, AddClanResult

DEFAULT_SETTINGS = {
    "bad_attack_percentage_threshold": 50,
    "bad_attack_stars_threshold": 1,
    "bad_attack_operator": "AND",
    "minimum_participating_wars": 3,
    "minimum_combined_issues": 2,
    "polling_interval_seconds": 120,
    "notification_thresholds": {"24h": True, "18h": True, "12h": True, "6h": True, "45m": True},
    "notification_destination": "admins",
}


class ClanService:
    def __init__(self, session: AsyncSession, client: ClashApiClient) -> None:
        self.session = session
        self.client = client

    async def add_clan(self, tag: str, actor: AdminUser) -> AddClanResult:
        normalized = self.client.normalized_tag(tag)
        existing = await self.session.scalar(
            select(Clan).where(Clan.clan_tag == normalized).with_for_update()
        )
        if existing:
            owns = existing.owner_admin_user_id == actor.id
            if not owns and not actor.is_global_operator:
                return AddClanResult(AddClanOutcome.EXISTS_WITHOUT_ACCESS, None)
            if not existing.enabled:
                existing.enabled = True
                return AddClanResult(AddClanOutcome.REENABLED, existing)
            return AddClanResult(AddClanOutcome.ALREADY_OWNED, existing)
        if not actor.is_global_operator:
            return AddClanResult(AddClanOutcome.OPERATOR_REQUIRED, None)
        data = await self.client.get_clan(normalized)
        clan = Clan(
            clan_tag=data["tag"],
            clan_name=data["name"],
            settings=dict(DEFAULT_SETTINGS),
            owner_admin_user_id=actor.id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(clan)
                await self.session.flush()
                self.session.add(ClanAdmin(clan_id=clan.id, admin_user_id=actor.id))
                await self.session.flush()
        except IntegrityError:
            concurrent = await self.session.scalar(
                select(Clan).where(Clan.clan_tag == normalized).with_for_update()
            )
            if concurrent and concurrent.owner_admin_user_id == actor.id:
                return AddClanResult(AddClanOutcome.ALREADY_OWNED, concurrent)
            return AddClanResult(AddClanOutcome.EXISTS_WITHOUT_ACCESS, None)
        return AddClanResult(AddClanOutcome.CREATED, clan)

    async def enabled_clans(self) -> list[Clan]:
        return list((await self.session.scalars(select(Clan).where(Clan.enabled.is_(True)))).all())
