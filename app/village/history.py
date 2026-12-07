"""Read-only calendar history of observed facts, never invented upgrades/full.

Intervals are (lower, upper]. Cross-month changes remain uncertain. Catalogue
milestone attribution must be a separate versioned calculation; raw section
changes are explicitly not completed-step counters.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONPATH

from app.village.models import (
    VillageChronologyInterval,
    VillageChronologyPoint,
    VillageLink,
    VillageObservation,
)
from app.village.ownership import OwnershipService
from app.village.preferences import controls
from app.village.security import PrivateActor


@dataclass(frozen=True)
class ChangeInterval:
    section: str
    lower_at: datetime
    upper_at: datetime
    confirmed_in_month: bool
    crosses_month_boundary: bool
    quality: str = "OBSERVED"


@dataclass(frozen=True)
class MonthHistory:
    timezone: str
    year: int
    month: int
    observation_count: int
    undated_observation_count: int
    intervals: tuple[ChangeInterval, ...]
    page: int
    has_more: bool
    # There is no approved canonical game-step adapter yet.
    completed_milestones: int | None = None
    chronology_pending: bool = False


@dataclass(frozen=True)
class HallObservation:
    observation_id: int
    capture_at: datetime
    level: int | None


@dataclass(frozen=True)
class ObservedHalls:
    village: str
    observations: tuple[HallObservation, ...]
    has_more: bool
    page: int
    first_full_at: datetime | None = None
    measured_full_duration: int | None = None


def month_bounds(year: int, month: int, timezone: str) -> tuple[datetime, datetime]:
    if (
        type(year) is not int
        or not 1970 <= year <= 9998
        or type(month) is not int
        or not 1 <= month <= 12
    ):
        raise ValueError("Invalid calendar month")
    if not isinstance(timezone, str) or len(timezone) > 64:
        raise ValueError("Invalid timezone")
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Unknown timezone") from None
    start = datetime(year, month, 1, tzinfo=zone)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=zone)
    return start.astimezone(UTC), end.astimezone(UTC)


class HistoryService:
    PAGE_SIZE = 25

    def __init__(self, ownership: OwnershipService) -> None:
        self.ownership = ownership

    @asynccontextmanager
    async def observed_halls(
        self, actor: PrivateActor, link_id: int, generation: str, village: str, *, page: int = 0
    ) -> AsyncIterator[ObservedHalls]:
        from app.village.facade import HALL

        if village not in HALL or type(page) is not int or not 0 <= page <= 999:
            raise ValueError("Invalid hall history scope")
        section, numeric_id = HALL[village]
        path = f'$[*] ? (@.section == "{section}" && @.data_id == {numeric_id})'
        async with self.ownership.authorized_session(actor, link_id, generation) as (
            session,
            account,
        ):
            records = func.jsonb_path_query_array(
                VillageObservation.payload["records"], cast(path, JSONPATH)
            )
            rows = (
                await session.execute(
                    select(VillageObservation.id, VillageObservation.source_at, records)
                    .where(
                        VillageObservation.account_id == account.account_id,
                        VillageObservation.source_at.is_not(None),
                        VillageObservation.payload["sections"].contains([section]),
                    )
                    .order_by(VillageObservation.source_at.desc(), VillageObservation.id.desc())
                    .offset(page * self.PAGE_SIZE)
                    .limit(self.PAGE_SIZE + 1)
                )
            ).all()
            observations = []
            for identifier, capture, halls in rows[: self.PAGE_SIZE]:
                if (
                    not isinstance(identifier, int)
                    or not isinstance(capture, datetime)
                    or not isinstance(halls, list)
                ):
                    raise TypeError("Invalid stored hall evidence")
                level = None
                if (
                    len(halls) == 1
                    and isinstance(halls[0], dict)
                    and halls[0].get("count") == 1
                    and type(halls[0].get("level")) is int
                ):
                    level = halls[0]["level"]
                observations.append(HallObservation(identifier, capture, level))
            yield ObservedHalls(village, tuple(observations), len(rows) > self.PAGE_SIZE, page)

    @asynccontextmanager
    async def month(
        self,
        actor: PrivateActor,
        link_id: int,
        generation: str,
        year: int,
        month: int,
        *,
        timezone: str | None = None,
        page: int = 0,
    ) -> AsyncIterator[MonthHistory]:
        if type(page) is not int or not 0 <= page <= 10_000:
            raise ValueError("Invalid history page")
        async with self.ownership.authorized_session(actor, link_id, generation) as (
            session,
            account,
        ):
            if timezone is None:
                link = await session.get(VillageLink, link_id)
                assert link is not None
                timezone = controls(link.preferences)["timezone"]
            start, end = month_bounds(year, month, timezone)
            pending = await session.scalar(
                select(VillageObservation.id)
                .where(
                    VillageObservation.account_id == account.account_id,
                    VillageObservation.source_at.is_not(None),
                    func.jsonb_array_length(VillageObservation.payload["sections"]) > 0,
                    ~select(VillageChronologyPoint.observation_id)
                    .where(
                        VillageChronologyPoint.observation_id == VillageObservation.id,
                    )
                    .exists(),
                )
                .limit(1)
            )
            count = await session.scalar(
                select(func.count())
                .select_from(VillageObservation)
                .where(
                    VillageObservation.account_id == account.account_id,
                    VillageObservation.source_at >= start,
                    VillageObservation.source_at < end,
                )
            )
            undated = await session.scalar(
                select(func.count())
                .select_from(VillageObservation)
                .where(
                    VillageObservation.account_id == account.account_id,
                    VillageObservation.source_at.is_(None),
                )
            )
            changes = (
                await session.scalars(
                    select(VillageChronologyInterval)
                    .where(
                        VillageChronologyInterval.account_id == account.account_id,
                        VillageChronologyInterval.active.is_(True),
                        # Interval can intersect several months; never silently assign it
                        # to the ingestion month or distribute upgrades over those months.
                        VillageChronologyInterval.lower_at < end,
                        VillageChronologyInterval.upper_at >= start,
                    )
                    .order_by(VillageChronologyInterval.upper_at, VillageChronologyInterval.id)
                    .offset(page * self.PAGE_SIZE)
                    .limit(self.PAGE_SIZE + 1)
                )
            ).all()
            yield MonthHistory(
                timezone,
                year,
                month,
                count or 0,
                undated or 0,
                tuple(
                    ChangeInterval(
                        c.section,
                        c.lower_at,
                        c.upper_at,
                        start <= c.upper_at < end,
                        c.lower_at < start or c.upper_at >= end,
                        c.quality,
                    )
                    for c in changes[: self.PAGE_SIZE]
                ),
                page,
                len(changes) > self.PAGE_SIZE,
                chronology_pending=pending is not None,
            )
