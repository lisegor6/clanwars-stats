from dataclasses import replace
from datetime import timedelta

import pytest
from test_village_ingestion import ACTOR, NOW, OTHER, accept, sample

from app.village.canonical import Catalogue, Definition, Transition
from app.village.hall_history import HallHistoryService, duration_bounds
from app.village.security import PersonalAccessDenied

pytest_plugins = ("test_village_ingestion",)


def catalogue(version="synthetic-v1", maximum=3):
    hall = Definition(
        "hall",
        1000001,
        "home",
        "buildings",
        "hall",
        "Synthetic hall",
        "level",
        tuple((h, 1) for h in range(1, 6)),
        tuple(Transition(h, h, (), 0, None) for h in range(1, 6)),
        ("synthetic",),
    )
    hero = Definition(
        "hero",
        28000000,
        "home",
        "heroes",
        "heroes",
        "Synthetic hero",
        "level",
        tuple((h, 1) for h in range(1, 6)),
        tuple(Transition(h, 1, (), 0, None) for h in range(1, maximum + 1)),
        ("synthetic",),
    )
    return Catalogue(version, (hall, hero), tuple(("home", h, True) for h in range(1, 6)))


def data(hall, hero, at):
    return sample(hero, at=at, buildings=[{"data": 1000001, "lvl": hall}], buildings2=[])


def test_duration_bounds_are_interval_subtraction_not_registration_date():
    assert duration_bounds(
        NOW, NOW + timedelta(days=2), NOW + timedelta(days=5), NOW + timedelta(days=8)
    ) == (3 * 86400, 8 * 86400)
    assert duration_bounds(None, NOW, NOW, NOW + timedelta(days=8)) == (None, None)
    assert duration_bounds(NOW, NOW + timedelta(days=2), None, NOW + timedelta(days=2)) == (
        0,
        2 * 86400,
    )
    with pytest.raises(ValueError):
        duration_bounds(NOW, NOW, NOW, NOW)


async def test_unknown_initial_start_and_first_full_version_survive_patch(workflow):
    imports, account, clock = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, data(3, 2, NOW))
    clock[0] = NOW + timedelta(days=2)
    await accept(imports, account, data(3, 3, clock[0]))
    imports.catalogue = catalogue("synthetic-v2", maximum=4)
    clock[0] = NOW + timedelta(days=4)
    await accept(imports, account, data(3, 3, clock[0]))
    service = HallHistoryService(imports.ownership)
    async with service.episodes(ACTOR, account.link_id, account.generation, "home") as history:
        assert len(history.episodes) == 1
        e = history.episodes[0]
        assert e.start_lower is None and e.start_upper == NOW
        assert e.full_upper == NOW + timedelta(days=2)
        assert e.full_catalogue == "synthetic-v1"
        assert e.duration_upper_seconds is None
    with pytest.raises(PersonalAccessDenied):
        async with service.episodes(OTHER, account.link_id, account.generation, "home"):
            pytest.fail("Foreign hall history leaked")


async def test_observed_promotion_and_late_full_lower_bound(workflow):
    imports, account, clock = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, data(2, 2, NOW))
    clock[0] = NOW + timedelta(days=2)
    await accept(imports, account, data(3, 2, clock[0]))
    clock[0] = NOW + timedelta(days=8)
    await accept(imports, account, data(3, 3, clock[0]))
    # A late not-full observation tightens the lower completion bound.
    await accept(imports, account, data(3, 2, NOW + timedelta(days=5)))
    service = HallHistoryService(imports.ownership)
    async with service.episodes(ACTOR, account.link_id, account.generation, "home") as history:
        e = history.episodes[0]
        assert e.hall == 3 and e.previous_hall == 2
        assert (e.start_lower, e.start_upper) == (NOW, NOW + timedelta(days=2))
        assert e.full_lower == NOW + timedelta(days=5)
        assert (e.duration_lower_seconds, e.duration_upper_seconds) == (3 * 86400, 8 * 86400)
        assert history.episodes[1].start_lower is None
        assert history.episodes[1].full_upper is None


async def test_raw_conflict_invalidates_full_even_after_catalogue_change(workflow):
    imports, account, clock = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, data(2, 2, NOW))
    clock[0] = NOW + timedelta(days=2)
    await accept(imports, account, data(3, 3, clock[0]))
    imports.catalogue = catalogue("synthetic-v2", maximum=4)
    await accept(imports, account, data(3, 2, clock[0]))
    async with HallHistoryService(imports.ownership).episodes(
        ACTOR, account.link_id, account.generation, "home"
    ) as history:
        assert history.episodes[0].full_upper is None


async def test_promotion_without_proven_full_is_not_called_completed(workflow):
    imports, account, clock = workflow
    imports.catalogue = catalogue()
    for day, hall in ((0, 2), (2, 3), (4, 4)):
        clock[0] = NOW + timedelta(days=day)
        await accept(imports, account, data(hall, 2, clock[0]))
    async with HallHistoryService(imports.ownership).episodes(
        ACTOR, account.link_id, account.generation, "home"
    ) as history:
        old = history.episodes[1]
        assert old.hall == 3 and old.full_upper is None
        assert old.promoted_observed_at == NOW + timedelta(days=4)


async def test_hall_promotion_is_a_completed_milestone_not_a_new_baseline(workflow):
    from app.village.upgrade_history import UpgradeHistoryService

    imports, account, clock = workflow
    imports.catalogue = catalogue()
    await accept(imports, account, data(2, 2, NOW))
    clock[0] = NOW + timedelta(days=2)
    await accept(imports, account, data(3, 2, clock[0]))
    async with UpgradeHistoryService(imports.ownership).month(
        ACTOR,
        account.link_id,
        account.generation,
        "home",
        NOW.year,
        NOW.month,
        "UTC",
        catalogue="synthetic-v1",
    ) as history:
        assert any(("hall:3", 1) in interval.completed for interval in history.intervals)


async def test_new_patch_cannot_retroactively_approve_old_full_capture(workflow):
    imports, account, clock = workflow
    imports.catalogue = replace(catalogue(), effective_from=(NOW + timedelta(days=1)).isoformat())
    await accept(imports, account, data(3, 3, NOW))
    service = HallHistoryService(imports.ownership)
    async with service.episodes(ACTOR, account.link_id, account.generation, "home") as history:
        assert history.episodes[0].full_upper is None
    clock[0] = NOW + timedelta(days=2)
    await accept(imports, account, data(3, 3, clock[0]))
    async with service.episodes(ACTOR, account.link_id, account.generation, "home") as history:
        assert history.episodes[0].full_upper == clock[0]
        assert history.episodes[0].full_lower is None  # older state was not comparable
