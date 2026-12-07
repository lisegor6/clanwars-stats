import json
from dataclasses import replace
from datetime import timedelta

import pytest
from test_village_hall_episodes import catalogue, data
from test_village_ingestion import ACTOR, NOW, accept
from test_village_profile import FakeClient, encoded

from app.village.canonical import project
from app.village.facade import VillageFacade
from app.village.profile_projection import profile_sections
from app.village.profile_sync import ProfileSync

pytest_plugins = ("test_village_ingestion",)


def payload(level=2, **changes):
    return {
        "townHallLevel": 3,
        "heroes": [{"name": "Synthetic hero", "level": level, "maxLevel": 999, "village": "home"}],
        **changes,
    }


def test_compound_mapping_uses_catalogue_not_api_global_max_and_never_buildings():
    rows = profile_sections(catalogue(), "home", payload())
    assert len(rows) == 1 and rows[0].section == "heroes"
    r = rows[0].records[0]
    assert r["data_id"] == 28000000 and r["level"] == 2
    assert r["timer"] is None
    assert json.loads(r["details_json"])["active_status_unknown"] is True
    p = project(catalogue(), "home", 3, (r,), frozenset({"heroes"}), observation_consistent=False)
    hero = next(o for o in p.objects if o.definition == "hero")
    assert hero.maximum == 3  # not global maxLevel=999


def test_absent_empty_foreign_and_ambiguous_names_never_clear_an_export():
    assert not profile_sections(catalogue(), "home", {})
    assert not profile_sections(catalogue(), "home", {"heroes": []})
    assert not profile_sections(catalogue(), "builder", payload())
    c = catalogue()
    duplicate = replace(c.definitions[1], key="other-hero", data_id=28000001)
    assert not profile_sections(
        replace(c, definitions=c.definitions + (duplicate,)), "home", payload()
    )


@pytest.mark.parametrize("api_level,expected,conflict", [(3, 3, False), (1, 2, True)])
async def test_actual_poll_updates_supported_levels_without_export_rollback_or_faked_timers(
    workflow, api_level, expected, conflict
):
    imports, account, clock = workflow
    c = catalogue()
    imports.catalogue = c
    await accept(imports, account, data(3, 2, NOW))
    client = FakeClient()
    client.data = encoded(**payload(api_level))
    sync = ProfileSync(imports.ownership, client)
    clock[0] = NOW + timedelta(minutes=1)
    assert await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    assert len(client.calls) == 1
    async with VillageFacade(imports.ownership, c).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        section = next(s for s in view.sections if s.section == "heroes")
        assert section.source == "official_api" and section.capture_at is None
        assert section.conflicts is conflict
        assert section.provenance[0][0] == ("export" if conflict else "official_api")
        if not conflict:
            assert section.provenance[0][1] is None
            assert section.provenance[0][2] == clock[0]
        assert json.loads(section.records_json)[0]["level"] == expected
        assert view.exact_percent is None and view.full is not True
    # Historical selection is immutable export-only, not today's API overlay.
    async with imports.view(ACTOR, account.link_id, account.generation) as sections:
        assert (
            json.loads(next(s for s in sections if s.section == "heroes").records_json)[0]["level"]
            == 2
        )


async def test_conflicting_hall_does_not_mix_profile_generations(workflow):
    imports, account, _clock = workflow
    c = catalogue()
    imports.catalogue = c
    await accept(imports, account, data(3, 2, NOW))
    client = FakeClient()
    client.data = encoded(**payload(3, townHallLevel=4))
    sync = ProfileSync(imports.ownership, client)
    assert await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    async with VillageFacade(imports.ownership, c).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert next(s for s in view.sections if s.section == "heroes").source == "export"
        assert any("разные ратуши" in w for w in view.warnings)


async def test_newer_export_wins_over_an_older_profile_response(workflow):
    imports, account, clock = workflow
    c = catalogue()
    await accept(imports, account, data(3, 2, NOW))
    client = FakeClient()
    client.data = encoded(**payload(2))
    sync = ProfileSync(imports.ownership, client)
    assert await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    clock[0] = NOW + timedelta(minutes=2)
    await accept(imports, account, data(3, 3, clock[0]))
    async with VillageFacade(imports.ownership, c).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        s = next(s for s in view.sections if s.section == "heroes")
        assert s.source == "export" and json.loads(s.records_json)[0]["level"] == 3
