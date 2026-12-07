from datetime import timedelta

from sqlalchemy import select, text
from test_village_ingestion import accept, sample

from app.village.maintenance import PersonalMaintenance
from app.village.models import VillageChronologyCursor, VillageChronologyPoint

pytest_plugins = ("test_village_ingestion",)


async def test_periodic_legacy_backfill_bounded_idempotent(workflow, pg_factory):
    imports, account, clock = workflow
    await accept(imports, account, sample())
    # Simulate old09 rows: clearing only our derived10 data, never source facts.
    async with pg_factory() as session:
        await session.execute(
            text(
                "TRUNCATE village_chronology_points, village_chronology_revisions, village_chronology_intervals, village_chronology_cursors"
            )
        )
        await session.commit()
    job = PersonalMaintenance(imports)
    await job.run()
    async with pg_factory() as session:
        points = (await session.scalars(select(VillageChronologyPoint))).all()
        assert len(points) == 4
        cursor = await session.get(VillageChronologyCursor, account.account_id)
        assert cursor.last_observation_id == points[0].observation_id
        assert cursor.attempted_at == clock[0]
    await job.run()
    clock[0] += timedelta(seconds=61)
    await job.run()
    async with pg_factory() as session:
        assert len((await session.scalars(select(VillageChronologyPoint))).all()) == 4


async def test_cleanup_failure_and_poison_fact_retry_does_not_erase_cursor(
    workflow, pg_factory, monkeypatch
):
    from sqlalchemy.exc import SQLAlchemyError

    import app.village.maintenance as module

    imports, account, clock = workflow
    await accept(imports, account, sample())

    async def fail_cleanup():
        raise SQLAlchemyError("synthetic")

    async def fail_index(*args):
        raise ValueError("synthetic")

    monkeypatch.setattr(imports, "cleanup_previews", fail_cleanup)
    monkeypatch.setattr(module, "index_observation", fail_index)
    await PersonalMaintenance(imports).run()
    async with pg_factory() as session:
        cursor = await session.get(VillageChronologyCursor, account.account_id)
        assert cursor.last_observation_id == 0 and cursor.attempted_at == clock[0]
