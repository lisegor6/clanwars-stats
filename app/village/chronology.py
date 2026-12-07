"""Bounded adjacent-point reconciliation; original facts/audit trail never change."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.village.models import VillageChronologyInterval as Edge
from app.village.models import VillageChronologyPoint as Point
from app.village.models import VillageChronologyRevision as Revision
from app.village.models import VillageObservation


async def group(
    session: AsyncSession, account: int, section: str, at: datetime, direction: int = 0
):
    relation = Point.source_at == at
    if direction < 0:
        relation = Point.source_at < at
    elif direction > 0:
        relation = Point.source_at > at
    row = (
        await session.execute(
            select(
                Point.source_at,
                func.min(Point.semantic_hash),
                func.max(Point.semantic_hash),
            )
            .where(Point.account_id == account, Point.section == section, relation)
            .group_by(Point.source_at)
            .order_by(Point.source_at.desc() if direction < 0 else Point.source_at)
            .limit(1)
        )
    ).first()
    return (row[0], row[1] if row[1] == row[2] else None) if row else None


async def index_observation(session: AsyncSession, observation: VillageObservation) -> None:
    """Caller holds account lock. Reconcile at most the two neighboring edges.

    Event lineage survives bound refinement when before/after states agree;
    endpoint revisions are append-only, old derived edges become inactive.
    Conflicting same-time states are a separate unresolved branch.
    """
    from app.village.ingestion import semantic_records

    at = observation.source_at
    if at is None:
        return
    for section in observation.payload.get("sections", []):
        if await session.get(Point, (observation.id, section)):
            continue
        records = [r for r in observation.payload["records"] if r["section"] == section]
        digest = hashlib.sha256(
            json.dumps(semantic_records(records), sort_keys=True).encode()
        ).hexdigest()
        session.add(
            Point(
                observation_id=observation.id,
                section=section,
                account_id=observation.account_id,
                source_at=at,
                semantic_hash=digest,
            )
        )
        await session.flush()
        center = await group(session, observation.account_id, section, at)
        assert center is not None
        previous = await group(session, observation.account_id, section, at, -1)
        following = await group(session, observation.account_id, section, at, 1)
        old = (
            await session.scalars(
                select(Edge)
                .where(
                    Edge.account_id == observation.account_id,
                    Edge.section == section,
                    Edge.active.is_(True),
                    Edge.lower_at <= at,
                    Edge.upper_at >= at,
                )
                .order_by(Edge.lower_at, Edge.id)
            )
        ).all()
        desired = [
            (left, right)
            for left, right in ((previous, center), (center, following))
            if left and right and (left[1] is None or right[1] is None or left[1] != right[1])
        ]

        # Adding identical same-time evidence leaves existing edge versions alone.
        def signature(edge):
            return edge.lower_at, edge.upper_at, edge.before_hash, edge.after_hash

        if {signature(e) for e in old} == {(a[0], b[0], a[1], b[1]) for a, b in desired}:
            continue
        revision = Revision(id=uuid.uuid4().hex, observation_id=observation.id, section=section)
        session.add(revision)
        await session.flush()
        for edge in old:
            edge.active = False
        for left, right in desired:
            inherited = next(
                (e.event_key for e in old if e.before_hash == left[1] and e.after_hash == right[1]),
                None,
            )
            key = (
                inherited
                or hashlib.sha256(
                    json.dumps(
                        [
                            observation.account_id,
                            section,
                            left[0].isoformat(),
                            right[0].isoformat(),
                            left[1],
                            right[1],
                        ]
                    ).encode()
                ).hexdigest()
            )
            session.add(
                Edge(
                    id=uuid.uuid4().hex,
                    event_key=key,
                    revision_id=revision.id,
                    account_id=observation.account_id,
                    section=section,
                    lower_at=left[0],
                    upper_at=right[0],
                    before_hash=left[1],
                    after_hash=right[1],
                    quality="CONFLICT" if left[1] is None or right[1] is None else "OBSERVED",
                    active=True,
                )
            )
