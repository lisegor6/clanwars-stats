from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from test_village_ingestion import ACTOR, NOW, OTHER, accept, sample

from app.village.facade import VillageFacade
from app.village.history import HistoryService
from app.village.models import VillageChronologyInterval as Edge
from app.village.models import VillageImportPreview, VillageObservation, VillageStateChange
from app.village.quality import ImportStatus

pytest_plugins = ("test_village_ingestion",)


@pytest.mark.parametrize("late_level,expected_lower,expected_upper", [(3, 0, 1), (2, 1, 70)])
async def test_late_facts_refine_bounds_not_current_or_audit(
    workflow, pg_factory, late_level, expected_lower, expected_upper
):
    imports, account, clock = workflow
    await accept(imports, account, sample())
    clock[0] += timedelta(days=70)
    await accept(imports, account, sample(3, clock[0]))
    async with pg_factory() as session:
        old = (
            await session.scalars(
                select(Edge).where(Edge.section == "heroes", Edge.active.is_(True))
            )
        ).one()
        lineage = old.event_key
    _preview, result = await accept(imports, account, sample(late_level, NOW + timedelta(days=1)))
    assert result.quality[1].status == ImportStatus.STALE
    async with pg_factory() as session:
        current = (
            await session.scalars(
                select(Edge).where(Edge.section == "heroes", Edge.active.is_(True))
            )
        ).one()
        assert current.lower_at == NOW + timedelta(days=expected_lower)
        assert current.upper_at == NOW + timedelta(days=expected_upper)
        assert current.event_key == lineage
        audit = (await session.scalars(select(VillageStateChange))).one()
        assert audit.lower_at == NOW and audit.upper_at == clock[0]
    history = HistoryService(imports.ownership)
    async with history.month(ACTOR, account.link_id, account.generation, 2026, 11) as month:
        assert bool(month.intervals) == (late_level == 2)
    async with VillageFacade(imports.ownership).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert view.hall_level == 3 and view.exact_percent is None and view.full is None
        assert '"level": 3' in next(s.records_json for s in view.sections if s.section == "heroes")


async def test_equal_time_conflict_branch_and_undated_owner_view(workflow, pg_factory):
    imports, account, clock = workflow
    _preview, result = await accept(imports, account, sample(timestamp=None))
    assert all(q.status == ImportStatus.UNDATED for q in result.quality)
    facade = VillageFacade(imports.ownership)
    async with facade.view(ACTOR, account.link_id, account.generation, "home") as view:
        assert view.sections and all(s.capture_at is None for s in view.sections)
        assert any("дата игрового" in w for w in view.warnings)
    await accept(imports, account, sample())
    _, conflict = await accept(imports, account, sample(99))
    assert (
        next(q.status for q in conflict.quality if q.section == "heroes") == ImportStatus.CONFLICT
    )
    clock[0] += timedelta(days=1)
    await accept(imports, account, sample(3, clock[0]))
    async with pg_factory() as session:
        edge = (
            await session.scalars(
                select(Edge).where(Edge.section == "heroes", Edge.active.is_(True))
            )
        ).one()
        assert edge.quality == "CONFLICT" and edge.before_hash is None
    async with facade.view(
        ACTOR, account.link_id, account.generation, "home", observation_id=conflict.observation_id
    ) as view:
        assert view.sections and view.exact_percent is None
    with pytest.raises(Exception) as denied:
        async with facade.view(OTHER, account.link_id, account.generation, "home"):
            pytest.fail("foreign view")
    from app.village.security import PersonalAccessDenied

    assert isinstance(denied.value, PersonalAccessDenied)


async def test_periodic_cleanup_and_source_immutability(workflow, pg_factory):
    imports, account, clock = workflow
    await accept(imports, account, sample())
    pending = await imports.preview(ACTOR, account.link_id, account.generation, sample())
    clock[0] += timedelta(minutes=11)
    assert await imports.cleanup_previews(limit=1) == 1
    assert await imports.cleanup_previews(limit=1) == 1
    assert await imports.cleanup_previews() == 0
    async with pg_factory() as session:
        assert await session.get(VillageImportPreview, pending.nonce) is None
        assert await session.scalar(select(func.count()).select_from(VillageObservation)) == 1
    with pytest.raises(DBAPIError):
        async with pg_factory() as session, session.begin():
            await session.execute(text("UPDATE village_observations SET payload='{}'"))
    with pytest.raises(ValueError):
        await imports.cleanup_previews(limit=True)


async def test_gate_timeout_releases_account_for_unlink(workflow):
    imports, account, _ = workflow
    imports.ownership.disclosure_seconds = 1
    with pytest.raises(TimeoutError):
        async with imports.ownership.disclosure(ACTOR, account.link_id, account.generation):
            await asyncio.Event().wait()
    await asyncio.wait_for(
        imports.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True), 1
    )
