from datetime import timedelta

from sqlalchemy import func, select
from test_village_hall_episodes import catalogue, data
from test_village_ingestion import ACTOR, NOW, accept

from app.village.maintenance import PersonalMaintenance
from app.village.models import (
    VillageCalculationCursor,
    VillageCalculationPoint,
    VillageUpgradeInterval,
)
from app.village.upgrade_history import UpgradeHistoryService

pytest_plugins = ("test_village_ingestion",)


async def test_legacy_raw_imports_rebuild_in_bounded_idempotent_versioned_batches(
    workflow, pg_factory
):
    imports, account, clock = workflow
    for day, hero in ((0, 1), (1, 2), (2, 3)):
        clock[0] = NOW + timedelta(days=day)
        await accept(imports, account, data(3, hero, clock[0]))
    imports.catalogue = catalogue()
    job = PersonalMaintenance(imports)
    await job.calculations()
    async with pg_factory() as session:
        assert await session.scalar(select(func.count()).select_from(VillageCalculationPoint)) == 2
        cursor = await session.get(VillageCalculationCursor, (account.account_id, "synthetic-v1"))
        assert cursor.last_observation_id == 2
    await job.calculations()  # fairness cooldown; no second batch at same instant
    clock[0] += timedelta(seconds=31)
    await job.calculations()
    async with UpgradeHistoryService(imports.ownership).month(
        ACTOR,
        account.link_id,
        account.generation,
        "home",
        2026,
        10,
        "UTC",
        catalogue="synthetic-v1",
    ) as history:
        assert history.confirmed_total == 2
    clock[0] += timedelta(seconds=31)
    await job.calculations()
    async with pg_factory() as session:
        assert await session.scalar(select(func.count()).select_from(VillageCalculationPoint)) == 3
        assert await session.scalar(select(func.count()).select_from(VillageUpgradeInterval)) == 2
    imports.catalogue = catalogue("synthetic-v2", 4)
    await job.calculations()
    async with pg_factory() as session:
        assert await session.scalar(select(func.count()).select_from(VillageCalculationCursor)) == 2
        # Existing V1 facts remain permanent and unchanged.
        assert (
            await session.scalar(
                select(func.count())
                .select_from(VillageCalculationPoint)
                .where(VillageCalculationPoint.catalogue_version == "synthetic-v1")
            )
            == 3
        )


async def test_backfill_stops_after_revoke_and_while_war_tracker_is_busy(workflow, pg_factory):
    imports, account, _clock = workflow
    await accept(imports, account, data(3, 1, NOW))
    imports.catalogue = catalogue()
    await PersonalMaintenance(imports, busy=lambda: True).calculations()
    await imports.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True)
    await PersonalMaintenance(imports).calculations()
    async with pg_factory() as session:
        assert await session.scalar(select(func.count()).select_from(VillageCalculationPoint)) == 0
        assert await session.scalar(select(func.count()).select_from(VillageCalculationCursor)) == 0


async def test_poison_backfill_keeps_raw_facts_and_fairness_retry_cursor(
    workflow, pg_factory, monkeypatch
):
    import app.village.maintenance as module

    imports, account, clock = workflow
    await accept(imports, account, data(3, 1, NOW))
    imports.catalogue = catalogue()

    async def fail(*args):
        raise ValueError("synthetic")

    monkeypatch.setattr(module, "index_calculation", fail)
    await PersonalMaintenance(imports).calculations()
    async with pg_factory() as session:
        cursor = await session.get(VillageCalculationCursor, (account.account_id, "synthetic-v1"))
        assert cursor.last_observation_id == 0 and cursor.attempted_at == clock[0]
        assert await session.scalar(select(func.count()).select_from(VillageCalculationPoint)) == 0
