"""Bounded private snapshot selection. Listing and selection never import data."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select

from app.village.models import VillageObservation
from app.village.ownership import OwnershipService
from app.village.security import PrivateActor


@dataclass(frozen=True)
class SnapshotChoice:
    id: int
    capture_at: datetime | None
    received_at: datetime
    sections: tuple[str, ...]


@dataclass(frozen=True)
class SnapshotPage:
    items: tuple[SnapshotChoice, ...]
    page: int
    has_more: bool


class SnapshotService:
    def __init__(self, ownership: OwnershipService):
        self.ownership = ownership

    @asynccontextmanager
    async def choices(
        self, actor: PrivateActor, link: int, generation: str, page: int = 0
    ) -> AsyncIterator[SnapshotPage]:
        if type(page) is not int or not 0 <= page <= 999:
            raise ValueError("Invalid snapshot page")
        async with self.ownership.authorized_session(actor, link, generation) as (
            session,
            account,
        ):
            rows = list(
                (
                    await session.scalars(
                        select(VillageObservation)
                        .where(VillageObservation.account_id == account.account_id)
                        .order_by(
                            VillageObservation.received_at.desc(), VillageObservation.id.desc()
                        )
                        .offset(page * 10)
                        .limit(11)
                    )
                ).all()
            )
            yield SnapshotPage(
                tuple(
                    SnapshotChoice(
                        row.id,
                        row.source_at,
                        row.received_at,
                        tuple(row.payload.get("sections", [])),
                    )
                    for row in rows[:10]
                ),
                page,
                len(rows) > 10,
            )
