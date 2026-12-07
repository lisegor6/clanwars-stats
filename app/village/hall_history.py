"""Hall episodes from persistent canonical evidence; no read-path backfill.

First full V1 remains visible after a catalogue patch. Conflicting later evidence
invalidates a claim rather than silently preserving an impossible completion.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import case, func, select

from app.village.facade import DISPLAY, REQUIRED
from app.village.models import VillageCalculationPoint as Point
from app.village.models import VillageChronologyPoint as RawPoint
from app.village.ownership import OwnershipService
from app.village.security import PrivateActor


@dataclass(frozen=True)
class HallEpisode:
    hall: int
    previous_hall: int | None
    start_lower: datetime | None
    start_upper: datetime
    promoted_observed_at: datetime | None
    full_lower: datetime | None
    full_upper: datetime | None
    full_catalogue: str | None
    duration_lower_seconds: int | None
    duration_upper_seconds: int | None


@dataclass(frozen=True)
class HallEpisodes:
    episodes: tuple[HallEpisode, ...]
    page: int
    has_more: bool


def duration_bounds(
    start_lower: datetime | None,
    start_upper: datetime,
    full_lower: datetime | None,
    full_upper: datetime | None,
) -> tuple[int | None, int | None]:
    if start_lower is None or full_upper is None:
        return None, None
    if any(t.tzinfo is None for t in (start_lower, start_upper, full_upper)):
        raise ValueError("Naive history timestamp")
    if not start_lower < start_upper <= full_upper:
        raise ValueError("Invalid hall completion bounds")
    lower = full_lower or start_lower
    if lower.tzinfo is None or lower > full_upper:
        raise ValueError("Invalid full observation bounds")
    return max(0, int((lower - start_upper).total_seconds())), int(
        (full_upper - start_lower).total_seconds()
    )


class HallHistoryService:
    PAGE_SIZE = 4

    def __init__(self, ownership: OwnershipService):
        self.ownership = ownership

    @asynccontextmanager
    async def episodes(
        self, actor: PrivateActor, link: int, generation: str, village: str, *, page: int = 0
    ) -> AsyncIterator[HallEpisodes]:
        if village not in REQUIRED or type(page) is not int or not 0 <= page <= 999:
            raise ValueError("Invalid hall episode page")
        async with self.ownership.authorized_session(actor, link, generation) as (session, account):
            p = Point
            # Hall identity does not depend on catalogue prices. Deduplicate the
            # same raw capture calculated under several catalogue versions.
            level = p.payload["hall"].as_integer()
            groups = (
                select(
                    p.source_at.label("at"),
                    case((func.min(level) == func.max(level), func.min(level)), else_=None).label(
                        "hall"
                    ),
                )
                .where(p.account_id == account.account_id, p.village == village)
                .group_by(p.source_at)
                .cte("hall_groups")
            )
            ordered = select(
                groups.c.at,
                groups.c.hall,
                func.lag(groups.c.hall).over(order_by=groups.c.at).label("previous"),
                func.lag(groups.c.at).over(order_by=groups.c.at).label("lower"),
            ).cte("hall_ordered")
            changes = (
                select(ordered)
                .where(
                    ordered.c.hall.is_not(None),
                    ordered.c.previous.is_(None) | (ordered.c.hall != ordered.c.previous),
                )
                .cte("hall_changes")
            )
            episodes = select(
                changes,
                func.lead(changes.c.at).over(order_by=changes.c.at).label("until"),
            ).cte("hall_episodes")
            rows = (
                await session.execute(
                    select(episodes)
                    .order_by(episodes.c.at.desc())
                    .offset(page * self.PAGE_SIZE)
                    .limit(self.PAGE_SIZE + 1)
                )
            ).all()
            result = []
            # A raw same-capture conflict is independent of catalogue version.
            conflict = (
                select(RawPoint.section)
                .where(
                    RawPoint.account_id == account.account_id,
                    RawPoint.source_at == p.source_at,
                    RawPoint.section.in_(tuple(s for s in DISPLAY[village] if s != "equipment")),
                )
                .group_by(RawPoint.section)
                .having(func.min(RawPoint.semantic_hash) != func.max(RawPoint.semantic_hash))
                .correlate(p)
                .exists()
            )
            for at, hall, previous, lower, until in rows[: self.PAGE_SIZE]:
                if (
                    not isinstance(at, datetime)
                    or type(hall) is not int
                    or (previous is not None and type(previous) is not int)
                    or (lower is not None and not isinstance(lower, datetime))
                    or (until is not None and not isinstance(until, datetime))
                ):
                    raise TypeError("Invalid stored hall evidence")
                # A decrease or an unobserved predecessor cannot establish a new
                # stage start. Do not pretend first registration was promotion.
                start_lower = lower if previous is not None and previous < hall else None
                full_query = select(p.source_at, p.catalogue_version).where(
                    p.account_id == account.account_id,
                    p.village == village,
                    p.payload["hall"].as_integer() == hall,
                    p.source_at >= at,
                    ~conflict,
                )
                if until is not None:
                    full_query = full_query.where(p.source_at < until)
                full = (
                    await session.execute(
                        full_query.group_by(p.source_at, p.catalogue_version)
                        .having(
                            func.min(p.semantic_hash) == func.max(p.semantic_hash),
                            func.bool_and(p.payload["full"].as_boolean().is_(True)),
                        )
                        .order_by(p.source_at, p.catalogue_version)
                        .limit(1)
                    )
                ).first()
                full_lower, full_upper, version = None, None, None
                if full is not None:
                    full_upper, version = full
                    full_lower = await session.scalar(
                        select(func.max(p.source_at)).where(
                            p.account_id == account.account_id,
                            p.village == village,
                            p.catalogue_version == version,
                            p.payload["hall"].as_integer() == hall,
                            p.payload["full"].as_boolean().is_(False),
                            p.payload["full_known"].as_boolean().is_(True),
                            p.source_at >= at,
                            p.source_at < full_upper,
                            ~conflict,
                        )
                    )
                minimum, maximum = duration_bounds(start_lower, at, full_lower, full_upper)
                result.append(
                    HallEpisode(
                        hall,
                        previous,
                        start_lower,
                        at,
                        until,
                        full_lower,
                        full_upper,
                        version,
                        minimum,
                        maximum,
                    )
                )
            yield HallEpisodes(tuple(result), page, len(rows) > self.PAGE_SIZE)
