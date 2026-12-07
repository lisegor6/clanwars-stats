"""Versioned completed-milestone intervals, separate from raw section changes.

Late snapshots refine intervals; changed catalogue semantics are a new baseline,
not upgrades. No negative upgrades and no invented dates or pre-link history.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Integer, cast, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.village.canonical import Projection
from app.village.history import month_bounds
from app.village.models import VillageCalculationPoint, VillageUpgradeInterval
from app.village.ownership import OwnershipService
from app.village.security import PrivateActor


@dataclass(frozen=True)
class CompletedDelta:
    completed: tuple[tuple[str, int], ...]
    regressions: tuple[str, ...]
    noncomparable: tuple[str, ...]


def delta(before: dict, after: dict) -> CompletedDelta:
    if before["catalogue"] != after["catalogue"] or before["village"] != after["village"]:
        raise ValueError("Different history scopes need separate baselines")
    old, new = dict(before["completed"]), dict(after["completed"])
    comparable = set(before["known"]) & set(after["known"])
    # A decreasing aggregate can mean merge, seasonal reset or conflict. Do not
    # combine that definition's positive counters with a fictional negative one.
    regressions = {k.rsplit(":", 1)[0] for k in comparable if new.get(k, 0) < old.get(k, 0)}
    changes = tuple(
        sorted(
            (k, new.get(k, 0) - old.get(k, 0))
            for k in comparable
            if k.rsplit(":", 1)[0] not in regressions and new.get(k, 0) > old.get(k, 0)
        )
    )
    return CompletedDelta(
        changes,
        tuple(sorted(regressions)),
        tuple(sorted(set(before["known"]) ^ set(after["known"]))),
    )


def fact(projection: Projection) -> dict:
    maxed: Counter[str] = Counter()
    for item in projection.objects:
        if (
            not item.consumed
            and item.branch in {"level", "module"}
            and item.maximum is not None
            and item.current == item.maximum
            and (
                item.active_target is None
                or item.branch == "level"
                and item.active_target > item.maximum
            )
            and f"{item.definition}:{item.maximum}" in projection.known_keys
        ):
            maxed[item.category] += item.copies
    return {
        "catalogue": projection.catalogue_version,
        "village": projection.village,
        "hall": projection.hall,
        "completed": list(projection.completed),
        "scope": list(projection.scope_signature),
        "known": list(projection.known_keys),
        "full": projection.progress.full_selected_scope,
        "full_known": not projection.issues and projection.progress.exact_percent is not None,
        "categories": {o.definition: o.category for o in projection.objects},
        "observed_progress": {
            "completed": projection.progress.completed,
            "total": projection.progress.total,
            "exact": projection.progress.exact_percent is not None,
            "maxed": dict(sorted(maxed.items())),
            "maxed_schema": "physical-v2",
        },
    }


async def _group(
    session: AsyncSession,
    account: int,
    version: str,
    village: str,
    at: datetime,
    direction: int = 0,
):
    p = VillageCalculationPoint
    relation = (
        p.source_at == at
        if direction == 0
        else p.source_at < at
        if direction < 0
        else p.source_at > at
    )
    row = (
        await session.execute(
            select(p.source_at, func.min(p.semantic_hash), func.max(p.semantic_hash))
            .where(
                p.account_id == account,
                p.catalogue_version == version,
                p.village == village,
                relation,
            )
            .group_by(p.source_at)
            .order_by(p.source_at.desc() if direction < 0 else p.source_at)
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    point = await session.scalar(
        select(p)
        .where(
            p.account_id == account,
            p.catalogue_version == version,
            p.village == village,
            p.source_at == row[0],
        )
        .order_by(p.observation_id)
        .limit(1)
    )
    assert point is not None
    return point, row[1] == row[2]


async def index_projection(session: AsyncSession, observation, projection: Projection) -> None:
    """Caller holds account lock; same transaction as accepted observation.

    One immutable point and at most two neighboring interval replacements. The
    payload deliberately contains no player tag, private settings or API fields.
    """
    import hashlib
    import json
    import uuid

    at = observation.source_at
    if at is None:
        return
    version, village, account = (
        projection.catalogue_version,
        projection.village,
        observation.account_id,
    )
    existing = await session.get(VillageCalculationPoint, (observation.id, village, version))
    if existing is not None:
        return
    payload = fact(projection)
    # Additive display statistics do not alter historical state equivalence or
    # create a false same-time conflict with earlier immutable calculation rows.
    digest = hashlib.sha256(
        json.dumps(
            {key: value for key, value in payload.items() if key != "observed_progress"},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    session.add(
        VillageCalculationPoint(
            observation_id=observation.id,
            village=village,
            catalogue_version=version,
            account_id=account,
            source_at=at,
            semantic_hash=digest,
            payload=payload,
        )
    )
    await session.flush()
    center = await _group(session, account, version, village, at)
    assert center is not None
    previous = await _group(session, account, version, village, at, -1)
    following = await _group(session, account, version, village, at, 1)
    e = VillageUpgradeInterval
    old = (
        await session.scalars(
            select(e)
            .where(
                e.account_id == account,
                e.catalogue_version == version,
                e.village == village,
                e.active.is_(True),
                e.lower_at <= at,
                e.upper_at >= at,
            )
            .order_by(e.lower_at, e.id)
        )
    ).all()
    desired = [
        (a, b)
        for a, b in ((previous, center), (center, following))
        if a and b and (not a[1] or not b[1] or a[0].semantic_hash != b[0].semantic_hash)
    ]
    # Same-time identical observations do not churn append-only edge lineage.
    signatures = {
        (
            a[0].source_at,
            b[0].source_at,
            a[0].semantic_hash if a[1] else None,
            b[0].semantic_hash if b[1] else None,
        )
        for a, b in desired
    }
    if signatures == {(x.lower_at, x.upper_at, x.before_hash, x.after_hash) for x in old}:
        return
    for edge in old:
        edge.active = False
    for a, b in desired:
        left, right = a[0], b[0]
        changes = delta(left.payload, right.payload) if a[1] and b[1] else None
        payload = {
            "completed": changes.completed if changes else (),
            "completed_total": sum(n for _, n in changes.completed) if changes else 0,
            "regressions": changes.regressions if changes else (),
            "noncomparable": changes.noncomparable if changes else (),
            "from_hall": left.payload["hall"] if a[1] else None,
            "to_hall": right.payload["hall"] if b[1] else None,
        }
        by_category: dict[str, int] = {}
        for milestone, copies in changes.completed if changes else ():
            category = right.payload.get("categories", {}).get(milestone.rsplit(":", 1)[0], "other")
            by_category[category] = by_category.get(category, 0) + copies
        payload["by_category"] = by_category
        session.add(
            e(
                id=uuid.uuid4().hex,
                account_id=account,
                village=village,
                catalogue_version=version,
                lower_at=left.source_at,
                upper_at=right.source_at,
                before_hash=left.semantic_hash if a[1] else None,
                after_hash=right.semantic_hash if b[1] else None,
                payload=payload,
                quality="OBSERVED" if changes else "CONFLICT",
                active=True,
            )
        )


@dataclass(frozen=True)
class UpgradeInterval:
    lower: datetime
    upper: datetime
    completed: tuple[tuple[str, int], ...]
    regressions: tuple[str, ...]
    noncomparable: tuple[str, ...]
    confirmed_in_month: bool
    quality: str
    catalogue: str


@dataclass(frozen=True)
class MonthlyUpgrades:
    intervals: tuple[UpgradeInterval, ...]
    has_more: bool
    page: int
    confirmed_total: int = 0
    uncertain_total: int = 0
    categories: tuple[tuple[str, int, int], ...] = ()
    start_observed: ObservedProgress | None = None
    end_observed: ObservedProgress | None = None


@dataclass(frozen=True)
class ObservedProgress:
    at: datetime
    completed: int
    total: int
    exact: bool
    maxed: tuple[tuple[str, int], ...]
    maxed_known: bool = True


def observed_progress(point, consistent: bool) -> ObservedProgress | None:
    """Old immutable rows stay valid; missing new summary is unknown, not zero."""
    value = point.payload.get("observed_progress")
    if not consistent or value is None:
        return None
    if (
        type(value) is not dict
        or set(value)
        not in (
            {"completed", "total", "exact", "maxed"},
            {"completed", "total", "exact", "maxed", "maxed_schema"},
        )
        or value.get("maxed_schema", "physical-v2") != "physical-v2"
        or type(value["completed"]) is not int
        or type(value["total"]) is not int
        or not 0 <= value["completed"] <= value["total"] <= 16384
        or type(value["exact"]) is not bool
        or value["exact"]
        and value["total"] == 0
        or type(value["maxed"]) is not dict
        or len(value["maxed"]) > 1000
        or any(
            type(k) is not str or type(n) is not int or not 0 <= n <= 10000
            for k, n in value["maxed"].items()
        )
    ):
        raise ValueError("Invalid stored observed progress")
    # Pre-fix defense summaries cannot distinguish consumed/branch copies.
    # Preserve valid observed levels, but do not certify their physical count.
    maxed_known = "maxed_schema" in value or set(value["maxed"]) <= {
        "heroes",
        "hero",
        "troop",
        "units",
        "spell",
        "spells",
        "pet",
        "pets",
        "walls",
        "wall",
    }
    if maxed_known and sum(value["maxed"].values()) > value["completed"]:
        raise ValueError("Maxed objects exceed confirmed milestones")
    return ObservedProgress(
        point.source_at,
        value["completed"],
        value["total"],
        value["exact"],
        tuple(sorted(value["maxed"].items())) if maxed_known else (),
        maxed_known,
    )


class UpgradeHistoryService:
    PAGE_SIZE = 12

    def __init__(self, ownership: OwnershipService):
        self.ownership = ownership

    @asynccontextmanager
    async def month(
        self,
        actor: PrivateActor,
        link: int,
        generation: str,
        village: str,
        year: int,
        month: int,
        timezone: str,
        *,
        catalogue: str,
        page: int = 0,
    ) -> AsyncIterator[MonthlyUpgrades]:
        if (
            village not in {"home", "builder"}
            or type(page) is not int
            or not 0 <= page <= 10000
            or not isinstance(catalogue, str)
            or not 1 <= len(catalogue) <= 128
        ):
            raise ValueError("Invalid completed history page")
        start, end = month_bounds(year, month, timezone)
        async with self.ownership.authorized_session(actor, link, generation) as (session, account):
            e = VillageUpgradeInterval
            filters = (
                e.account_id == account.account_id,
                e.village == village,
                e.catalogue_version == catalogue,
                e.active.is_(True),
                e.lower_at < end,
                e.upper_at >= start,
            )
            confirmed = (e.lower_at >= start) & (e.upper_at < end)
            total = e.payload["completed_total"].as_integer()
            sums = (
                await session.execute(
                    select(
                        func.coalesce(func.sum(total).filter(confirmed), 0),
                        func.coalesce(func.sum(total).filter(~confirmed), 0),
                    ).where(*filters)
                )
            ).one()
            rows = (
                await session.scalars(
                    select(e)
                    .where(*filters)
                    .order_by(e.upper_at, e.id)
                    .offset(page * self.PAGE_SIZE)
                    .limit(self.PAGE_SIZE + 1)
                )
            ).all()
            category = (
                func.jsonb_each_text(e.payload["by_category"])
                .table_valued("key", "value")
                .lateral()
            )
            category_sums = (
                await session.execute(
                    select(
                        category.c.key,
                        func.coalesce(
                            func.sum(cast(category.c.value, Integer)).filter(confirmed), 0
                        ),
                        func.coalesce(
                            func.sum(cast(category.c.value, Integer)).filter(~confirmed), 0
                        ),
                    )
                    .select_from(e)
                    .join(category, true())
                    .where(*filters)
                    .group_by(category.c.key)
                    .order_by(category.c.key)
                )
            ).all()
            category_totals: list[tuple[str, int, int]] = []
            for name, checked, uncertain in category_sums:
                if (
                    not isinstance(name, str)
                    or type(checked) is not int
                    or type(uncertain) is not int
                ):
                    raise ValueError("Invalid stored category summary")
                category_totals.append((name, checked, uncertain))
            point = VillageCalculationPoint
            bounds = (
                await session.execute(
                    select(func.min(point.source_at), func.max(point.source_at)).where(
                        point.account_id == account.account_id,
                        point.village == village,
                        point.catalogue_version == catalogue,
                        point.source_at >= start,
                        point.source_at < end,
                    )
                )
            ).one()
            observed = []
            for at in bounds:
                group = (
                    await _group(session, account.account_id, catalogue, village, at)
                    if at
                    else None
                )
                observed.append(observed_progress(group[0], group[1]) if group else None)
            yield MonthlyUpgrades(
                tuple(
                    UpgradeInterval(
                        x.lower_at,
                        x.upper_at,
                        tuple(tuple(p) for p in x.payload["completed"]),
                        tuple(x.payload["regressions"]),
                        tuple(x.payload["noncomparable"]),
                        # Changes occur in (lower,upper]; equality at month start cannot
                        # be definitely assigned to the new month.
                        x.lower_at >= start and x.upper_at < end,
                        x.quality,
                        x.catalogue_version,
                    )
                    for x in rows[: self.PAGE_SIZE]
                ),
                len(rows) > self.PAGE_SIZE,
                page,
                sums[0],
                sums[1],
                tuple(category_totals),
                observed[0],
                observed[1],
            )
