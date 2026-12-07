"""Independent interval oracles and real transactional PostgreSQL imports."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from test_village_ingestion import ACTOR, NOW, OTHER, accept, sample

from app.village.canonical import Catalogue, Definition, Transition
from app.village.models import VillageCalculationPoint as Point
from app.village.models import VillageObservation
from app.village.models import VillageUpgradeInterval as Edge
from app.village.security import PersonalAccessDenied
from app.village.upgrade_history import UpgradeHistoryService, delta, observed_progress

pytest_plugins = ("test_village_ingestion",)


def catalogue(version="synthetic-v1"):
    return Catalogue(
        version,
        (
            Definition(
                "hero",
                28000000,
                "home",
                "heroes",
                "heroes",
                "Synthetic",
                "level",
                ((3, 1),),
                tuple(Transition(i, 3, (), 0, None) for i in range(1, 6)),
                ("synthetic-test-oracle",),
            ),
        ),
        (("home", 3, True),),
    )


def point(completed, known=("a:1", "a:2"), **changes):
    return dict(catalogue="v", village="home", completed=completed, known=known, **changes)


def test_completed_counters_are_copy_weighted_not_record_changes():
    change = delta(point((("a:1", 4), ("a:2", 2))), point((("a:1", 4), ("a:2", 4))))
    assert change.completed == (("a:2", 2),)
    assert not change.regressions and not change.noncomparable


def test_regression_or_merge_does_not_create_positive_companion_upgrade():
    result = delta(point((("a:1", 4), ("a:2", 1))), point((("a:1", 2), ("a:2", 2))))
    assert not result.completed and result.regressions == ("a",)


def test_unknown_fields_are_not_interpreted_as_zero_completion():
    result = delta(point((), known=()), point((("a:1", 3),)))
    assert not result.completed and result.noncomparable == ("a:1", "a:2")


def test_observed_month_progress_preserves_unknown_legacy_and_conflicting_rows():
    old = SimpleNamespace(source_at=NOW, payload={})
    assert observed_progress(old, True) is None
    value = {"completed": 3, "total": 5, "exact": False, "maxed": {"heroes": 1}}
    row = SimpleNamespace(source_at=NOW, payload={"observed_progress": value})
    assert observed_progress(row, False) is None
    summary = observed_progress(row, True)
    assert summary.at == NOW and summary.completed == 3 and summary.total == 5
    assert summary.maxed == (("heroes", 1),) and summary.exact is False


@pytest.mark.parametrize(
    "changes",
    [
        {"completed": True},
        {"total": 2},
        {"total": 16385},
        {"exact": "false"},
        {"maxed": {"heroes": True}},
        {"maxed": {"heroes": 4}},
        {"unknown": 1},
        {"completed": 0, "total": 0, "exact": True},
    ],
)
def test_invalid_stored_month_progress_is_not_a_percentage(changes):
    value = dict({"completed": 3, "total": 5, "exact": False, "maxed": {"heroes": 1}}, **changes)
    with pytest.raises(ValueError):
        observed_progress(
            SimpleNamespace(source_at=NOW, payload={"observed_progress": value}), True
        )


async def test_month_shows_actual_first_last_observations_not_calendar_boundary(workflow):
    imports, account, clock = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, sample(2, at=NOW))
    clock[0] = NOW + timedelta(days=3)
    await accept(imports, account, sample(5, at=clock[0]))
    history = UpgradeHistoryService(imports.ownership)
    async with history.month(
        ACTOR,
        account.link_id,
        account.generation,
        "home",
        2026,
        10,
        "UTC",
        catalogue="synthetic-v1",
    ) as month:
        assert month.start_observed.at == NOW
        assert month.end_observed.at == clock[0]
        assert month.start_observed.completed == 2 and month.start_observed.total == 5
        assert month.end_observed.completed == 5 and month.end_observed.total == 5
        assert month.start_observed.maxed == () and month.end_observed.maxed == (("heroes", 1),)
        assert month.confirmed_total == 3
    async with history.month(
        ACTOR, account.link_id, account.generation, "home", 2026, 9, "UTC", catalogue="synthetic-v1"
    ) as month:
        assert month.start_observed is None and month.end_observed is None


@pytest.mark.parametrize("changed", [{"catalogue": "v2"}, {"village": "builder"}])
def test_changed_catalogue_is_not_player_progress(changed):
    after = point((("a:1", 2),))
    after.update(changed)
    with pytest.raises(ValueError):
        delta(point(()), after)


async def fetch_edges(factory):
    async with factory() as session:
        return list(
            (
                await session.scalars(
                    select(Edge)
                    .where(Edge.active.is_(True), Edge.village == "home")
                    .order_by(Edge.lower_at)
                )
            ).all()
        )


async def test_import_commits_canonical_history_and_late_snapshot_refines_bounds(
    workflow, pg_factory
):
    imports, account, _clock = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, sample(2, at=NOW - timedelta(hours=4)))
    await accept(imports, account, sample(3, at=NOW))
    initial = await fetch_edges(pg_factory)
    assert len(initial) == 1 and initial[0].payload["completed"] == [["hero:3", 1]]
    old_id = initial[0].id
    # Arrived late, same earlier state: completed bound becomes 2h tighter.
    await accept(imports, account, sample(2, at=NOW - timedelta(hours=2)))
    edges = await fetch_edges(pg_factory)
    assert len(edges) == 1
    assert edges[0].lower_at == NOW - timedelta(hours=2)
    assert edges[0].payload["completed"] == [["hero:3", 1]]
    async with pg_factory() as session:
        assert (await session.get(Edge, old_id)).active is False
        assert await session.scalar(select(func.count()).select_from(Point)) == 6  # both villages
    history = UpgradeHistoryService(imports.ownership)
    async with history.month(
        ACTOR, account.link_id, account.generation, "home", 2026, 9, "UTC", catalogue="synthetic-v1"
    ) as month:
        assert month.confirmed_total == 0 and month.uncertain_total == 1
    async with history.month(
        ACTOR,
        account.link_id,
        account.generation,
        "home",
        2026,
        10,
        "UTC",
        catalogue="synthetic-v1",
    ) as month:
        assert month.confirmed_total == 0 and month.uncertain_total == 1
    with pytest.raises(PersonalAccessDenied):
        async with history.month(
            OTHER,
            account.link_id,
            account.generation,
            "home",
            2026,
            10,
            "UTC",
            catalogue="synthetic-v1",
        ):
            pytest.fail("Foreign canonical history leaked")
    # Reads are not a backfill/recalculation, and revoked generations stay denied.
    before = [x.id for x in await fetch_edges(pg_factory)]
    assert [x.id for x in await fetch_edges(pg_factory)] == before
    await imports.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True)
    with pytest.raises(PersonalAccessDenied):
        async with history.month(
            ACTOR,
            account.link_id,
            account.generation,
            "home",
            2026,
            10,
            "UTC",
            catalogue="synthetic-v1",
        ):
            pytest.fail("Revoked history leaked")


async def test_same_timestamp_conflict_does_not_certify_upgrade(workflow, pg_factory):
    imports, account, _ = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, sample(2, at=NOW - timedelta(hours=4)))
    await accept(imports, account, sample(3, at=NOW))
    await accept(imports, account, sample(4, at=NOW))
    edges = await fetch_edges(pg_factory)
    assert len(edges) == 1 and edges[0].quality == "CONFLICT"
    assert edges[0].payload["completed_total"] == 0
    async with pg_factory() as session:
        with pytest.raises(DBAPIError):
            await session.execute(text("UPDATE village_calculation_points SET payload='{}'"))
        await session.rollback()


async def test_legacy_display_metadata_does_not_create_same_time_gameplay_conflict(
    workflow, pg_factory, monkeypatch
):
    import app.village.upgrade_history as module

    imports, account, clock = workflow
    imports.catalogue = catalogue()
    original = module.fact

    def legacy(projection):
        value = original(projection)
        value.pop("observed_progress")
        return value

    # Produce an old immutable row at insertion, never disable its DB trigger.
    with monkeypatch.context() as patch:
        patch.setattr(module, "fact", legacy)
        await accept(imports, account, sample(2))
    # New observation differs only in the OTHER village, not this one's state.
    await accept(imports, account, sample(2, buildings2=[{"data": 1000034, "lvl": 3}]))
    async with pg_factory() as session:
        rows = (
            await session.scalars(
                select(Point).where(Point.village == "home").order_by(Point.observation_id)
            )
        ).all()
        assert len(rows) == 2 and rows[0].semantic_hash == rows[1].semantic_hash
        assert "observed_progress" not in rows[0].payload
        assert rows[1].payload["observed_progress"]["completed"] == 2
        legacy_payload = rows[0].payload
    clock[0] = NOW + timedelta(hours=1)
    await accept(imports, account, sample(3, at=clock[0]))
    edges = await fetch_edges(pg_factory)
    assert len(edges) == 1 and edges[0].quality != "CONFLICT"
    assert edges[0].payload["completed_total"] == 1
    async with pg_factory() as session:
        old = await session.scalar(
            select(Point).where(
                Point.village == "home", Point.observation_id == rows[0].observation_id
            )
        )
        assert old.payload == legacy_payload


async def test_initial_snapshot_and_new_catalogue_never_invent_prior_upgrades(workflow, pg_factory):
    imports, account, clock = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, sample(4, at=NOW))
    assert await fetch_edges(pg_factory) == []
    imports.catalogue = catalogue("synthetic-v2")
    clock[0] = NOW + timedelta(hours=4)
    await accept(imports, account, sample(5, at=clock[0]))
    assert await fetch_edges(pg_factory) == []  # different baselines
    async with pg_factory() as session:
        points = (await session.scalars(select(Point).where(Point.village == "home"))).all()
        assert {p.catalogue_version for p in points} == {"synthetic-v1", "synthetic-v2"}
        assert all(p.payload["full"] is False for p in points)  # missing buildings, no full scope


async def test_canonical_failure_rolls_back_raw_fact_and_history_together(
    workflow, pg_factory, monkeypatch
):
    imports, account, _ = workflow
    imports.catalogue = catalogue()

    async def fail(session, observation, projection):
        raise RuntimeError("synthetic-crash")

    monkeypatch.setattr("app.village.upgrade_history.index_projection", fail)
    preview = await imports.preview(ACTOR, account.link_id, account.generation, sample())
    with pytest.raises(RuntimeError, match="synthetic-crash"):
        await imports.confirm(
            ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
        )
    async with pg_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Point)) == 0
        assert await session.scalar(select(func.count()).select_from(VillageObservation)) == 0
