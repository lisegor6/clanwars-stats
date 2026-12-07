"""Independent API level oracle and actual atomic poll/revoke/history workflow."""

import json
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from test_village_hall_episodes import catalogue
from test_village_ingestion import ACTOR, NOW, OTHER
from test_village_profile import FakeClient, encoded
from test_village_profile_projection import payload

from app.village.models import VillageProfileFact
from app.village.profile_history import ProfileHistoryService, counters
from app.village.profile_sync import ProfileSync
from app.village.security import PersonalAccessDenied

pytest_plugins = ("test_village_ingestion",)


def test_api_completed_counters_use_explicit_levels_not_global_max_or_missing_entities():
    p = counters(catalogue(), payload(2), NOW)
    home = p["villages"]["home"]
    assert home["completed"] == [["hero:1", 1], ["hero:2", 1]]
    assert home["known"] == ["hero:1", "hero:2", "hero:3"]
    assert "full" not in home
    assert counters(catalogue(), payload(999), NOW)["villages"]["home"]["known"] == []
    assert counters(catalogue(), {"townHallLevel": 3}, NOW)["villages"]["home"]["completed"] == []
    assert counters(catalogue(), {}, NOW)["villages"] == {}


def test_api_patch_scope_never_retroactively_maps_an_old_response():
    c = replace(catalogue(), effective_from=(NOW + timedelta(days=1)).isoformat())
    assert counters(c, payload(3), NOW)["villages"] == {}
    assert counters(c, payload(3), NOW + timedelta(days=1))["villages"]["home"]["completed"]


async def poll(sync, client, clock, account, level):
    client.data = encoded(**payload(level))
    assert await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    clock[0] += timedelta(minutes=10)


async def test_atomic_persisted_baseline_delta_unchanged_poll_and_catalogue_change(workflow):
    imports, account, clock = workflow
    client = FakeClient()
    sync = ProfileSync(imports.ownership, client, catalogue=catalogue())
    history = ProfileHistoryService(imports.ownership)
    await poll(sync, client, clock, account, 2)
    async with history.page(
        ACTOR, account.link_id, account.generation, "home", "synthetic-v1"
    ) as page:
        assert page.baseline_only and not page.changes
    await poll(sync, client, clock, account, 3)
    async with history.page(
        ACTOR, account.link_id, account.generation, "home", "synthetic-v1"
    ) as page:
        assert page.changes[0].change.completed == (("hero:3", 1),)
        assert not page.has_more
        assert page.changes[0].after_received > page.changes[0].before_received
    await poll(sync, client, clock, account, 3)
    async with imports.ownership.factory() as session:
        assert await session.scalar(select(func.count()).select_from(VillageProfileFact)) == 2
    sync.catalogue = catalogue("synthetic-v2", maximum=4)
    await poll(sync, client, clock, account, 3)
    async with history.page(
        ACTOR, account.link_id, account.generation, "home", "synthetic-v2"
    ) as page:
        assert page.baseline_only and not page.changes
    with pytest.raises(PersonalAccessDenied):
        async with history.page(OTHER, account.link_id, account.generation, "home", "synthetic-v1"):
            pytest.fail("Foreign API history leaked")
    await imports.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True)
    with pytest.raises(PersonalAccessDenied):
        async with history.page(ACTOR, account.link_id, account.generation, "home", "synthetic-v1"):
            pytest.fail("Revoked API history leaked")


async def test_api_regression_does_not_turn_other_levels_into_fake_negative_upgrades(workflow):
    imports, account, clock = workflow
    client = FakeClient()
    sync = ProfileSync(imports.ownership, client, catalogue=catalogue())
    await poll(sync, client, clock, account, 3)
    await poll(sync, client, clock, account, 1)
    async with ProfileHistoryService(imports.ownership).page(
        ACTOR, account.link_id, account.generation, "home", "synthetic-v1"
    ) as page:
        assert page.changes[0].change.regressions == ("hero",)
        assert page.changes[0].change.completed == ()
    async with imports.ownership.factory() as session:
        rows = (
            await session.scalars(select(VillageProfileFact).order_by(VillageProfileFact.id))
        ).all()
        assert json.dumps(rows[0].payload) != json.dumps(rows[1].payload)
    await poll(sync, client, clock, account, 3)
    async with ProfileHistoryService(imports.ownership).page(
        ACTOR, account.link_id, account.generation, "home", "synthetic-v1"
    ) as page:
        assert page.changes[0].change.completed == ()  # recovery, not two new upgrades


@pytest.mark.parametrize("page", [-1, True, 1000, "0"])
async def test_api_history_validates_pages(workflow, page):
    imports, account, _ = workflow
    with pytest.raises(ValueError):
        async with ProfileHistoryService(imports.ownership).page(
            ACTOR, account.link_id, account.generation, "home", "synthetic-v1", page
        ):
            pytest.fail("Invalid page accepted")
