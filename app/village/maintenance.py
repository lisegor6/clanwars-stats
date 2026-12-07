"""Bounded personal-only preview expiry and legacy chronology catch-up."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.village.chronology import index_observation
from app.village.ingestion import ImportService, index_calculation
from app.village.models import (
    VillageAccount,
    VillageCalculationCursor,
    VillageChronologyCursor,
    VillageLink,
    VillageObservation,
)
from app.village.ownership import lock_scope

logger = logging.getLogger(__name__)


class PersonalMaintenance:
    def __init__(self, imports: ImportService, *, busy: Callable[[], bool] | None = None):
        self.imports = imports
        self.busy = busy or (lambda: False)

    async def run(self) -> None:
        try:
            await self.imports.cleanup_previews()
        except (SQLAlchemyError, TimeoutError):
            logger.warning("personal_preview_cleanup_failed")
        if self.busy():
            return
        owner = self.imports.ownership
        now = owner.clock()
        async with owner.factory() as session:
            accounts = (
                await session.scalars(
                    select(VillageAccount.id)
                    .outerjoin(
                        VillageChronologyCursor,
                        VillageAccount.id == VillageChronologyCursor.account_id,
                    )
                    .where(
                        (VillageChronologyCursor.attempted_at.is_(None))
                        | (VillageChronologyCursor.attempted_at < now - timedelta(seconds=30))
                    )
                    .order_by(
                        VillageChronologyCursor.attempted_at.asc().nulls_first(), VillageAccount.id
                    )
                    .limit(5)
                )
            ).all()
        for account in accounts:
            try:
                # Reserve fairness separately: a poison observation/blocked account must
                # not roll back its attempted_at and starve the next five accounts.
                async with asyncio.timeout(2), owner.factory() as session, session.begin():
                    await session.execute(
                        insert(VillageChronologyCursor)
                        .values(
                            account_id=account,
                            last_observation_id=0,
                            attempted_at=now,
                        )
                        .on_conflict_do_update(
                            index_elements=[VillageChronologyCursor.account_id],
                            set_={"attempted_at": now},
                        )
                    )
                async with asyncio.timeout(5), owner.factory() as session, session.begin():
                    await lock_scope(session, f"account:{account}")
                    cursor = await session.get(VillageChronologyCursor, account)
                    assert cursor is not None
                    observations = (
                        await session.scalars(
                            select(VillageObservation)
                            .where(
                                VillageObservation.account_id == account,
                                VillageObservation.id > cursor.last_observation_id,
                            )
                            .order_by(VillageObservation.id)
                            .limit(10)
                        )
                    ).all()
                    for observation in observations:
                        await index_observation(session, observation)
                        cursor.last_observation_id = observation.id
                    cursor.attempted_at = now
            except (SQLAlchemyError, TimeoutError, ValueError, KeyError):
                # Safe identifier-free diagnostic; no export or exception bodies.
                logger.warning("personal_chronology_catchup_failed")
        await self.calculations()

    async def calculations(self) -> None:
        catalogue = self.imports.catalogue
        if catalogue is None or self.busy():
            return
        owner, version = self.imports.ownership, catalogue.version
        now = owner.clock()
        c = VillageCalculationCursor
        async with owner.factory() as session:
            accounts = (
                await session.scalars(
                    select(VillageAccount.id)
                    .outerjoin(
                        c, (c.account_id == VillageAccount.id) & (c.catalogue_version == version)
                    )
                    .where(
                        select(VillageLink.id)
                        .where(
                            VillageLink.account_id == VillageAccount.id,
                            VillageLink.unlinked_at.is_(None),
                        )
                        .exists(),
                        c.attempted_at.is_(None) | (c.attempted_at < now - timedelta(seconds=30)),
                    )
                    .order_by(c.attempted_at.asc().nulls_first(), VillageAccount.id)
                    .limit(2)
                )
            ).all()
        for account in accounts:
            try:
                # Fairness reservation survives a poison observation, but does
                # not create new work after the last active owner is revoked.
                async with asyncio.timeout(2), owner.factory() as session, session.begin():
                    await lock_scope(session, f"account:{account}")
                    if not await session.scalar(
                        select(VillageLink.id)
                        .where(VillageLink.account_id == account, VillageLink.unlinked_at.is_(None))
                        .limit(1)
                    ):
                        continue
                    await session.execute(
                        insert(c)
                        .values(
                            account_id=account,
                            catalogue_version=version,
                            last_observation_id=0,
                            attempted_at=now,
                        )
                        .on_conflict_do_update(
                            index_elements=[c.account_id, c.catalogue_version],
                            set_={"attempted_at": now},
                        )
                    )
                async with asyncio.timeout(5), owner.factory() as session, session.begin():
                    await lock_scope(session, f"account:{account}")
                    if not await session.scalar(
                        select(VillageLink.id)
                        .where(VillageLink.account_id == account, VillageLink.unlinked_at.is_(None))
                        .limit(1)
                    ):
                        continue
                    cursor = await session.get(c, (account, version))
                    assert cursor is not None
                    rows = (
                        await session.scalars(
                            select(VillageObservation)
                            .where(
                                VillageObservation.account_id == account,
                                VillageObservation.id > cursor.last_observation_id,
                            )
                            .order_by(VillageObservation.id)
                            .limit(2)
                        )
                    ).all()
                    for row in rows:
                        await index_calculation(session, row, catalogue)
                        cursor.last_observation_id = row.id
            except (SQLAlchemyError, TimeoutError, ValueError, KeyError):
                logger.warning("personal_calculation_catchup_failed")
