"""Scope, physical counts and durable partial-profile recovery regressions."""

import json
import os
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_village_canonical import calculate, record, supercharge_catalogue
from test_village_consumption import model, row
from test_village_hall_episodes import catalogue, data
from test_village_ingestion import ACTOR, NOW, accept
from test_village_profile import FakeClient
from test_village_profile_projection import payload

from app.village.canonical import project
from app.village.catalogue import load_packaged
from app.village.facade import REQUIRED, VillageFacade
from app.village.models import VillageProfileFact, VillageProfileHistoryPoint, VillageProfileMemory
from app.village.presentation import render_card, view_text
from app.village.profile import parse_profile
from app.village.profile_history import (
    ProfileHistoryService,
    counters,
    observed_delta,
    remember_high_water,
)
from app.village.profile_sync import ProfileSync
from app.village.upgrade_history import fact, observed_progress

pytest_plugins = ("test_village_ingestion",)


@pytest.mark.parametrize("parent_id,merge_id", [(1000008, 1000085), (1000009, 1000084)])
def test_real_merged_models_only_count_remaining_physical_objects(parent_id, merge_id):
    c = load_packaged()
    definitions = tuple(
        d for d in c.definitions if d.data_id in {parent_id, merge_id} and d.branch == "level"
    )
    c = replace(c, definitions=definitions, coverage=(("home", 16, True),))
    parent, merge = [
        next(d for d in definitions if d.data_id == identifier)
        for identifier in (parent_id, merge_id)
    ]
    merge_count = dict(merge.counts)[16]
    physical_count = dict(parent.counts)[16] - merge_count * merge.consumes[0].requirement.copies
    rows = (
        row(merge_id, max(t.target for t in merge.transitions if t.hall <= 16), merge_count),
        row(parent_id, max(t.target for t in parent.transitions if t.hall <= 16), physical_count),
    )
    p = project(
        c,
        "home",
        16,
        rows,
        frozenset({"buildings"}),
        observation_consistent=True,
        level_progress=True,
    )
    assert p.progress.full_selected_scope
    assert sum(fact(p)["observed_progress"]["maxed"].values()) == physical_count + merge_count
    assert observed_progress(SimpleNamespace(payload=fact(p), source_at=NOW), True).maxed_known


def test_home_and_builder_memory_are_independent_when_one_disappears():
    c = catalogue()
    hero = replace(
        c.definitions[1],
        key="builder-hero",
        data_id=28000003,
        village="builder",
        section="heroes2",
        name="Builder hero",
    )
    c = replace(
        c, definitions=c.definitions + (hero,), coverage=c.coverage + (("builder", 2, True),)
    )
    profile = payload(3, builderHallLevel=2)
    profile["heroes"].append({"name": "Builder hero", "level": 2, "village": "builderBase"})
    first = remember_high_water(counters(c, profile, NOW), None)
    only_builder = {
        "builderHallLevel": 2,
        "heroes": [{"name": "Builder hero", "level": 3, "village": "builderBase"}],
    }
    middle = remember_high_water(counters(c, only_builder, NOW), first)
    assert "home" not in middle["villages"]
    assert middle["memory"]["home"] == first["memory"]["home"]
    assert observed_delta(
        first["villages"]["builder"], middle["villages"]["builder"]
    ).completed == (("builder-hero:3", 1),)


def hall_model(village, hall):
    c = load_packaged()
    identifier = 1000001 if village == "home" else 1000034
    definitions = tuple(
        d
        for d in c.definitions
        if d.data_id in ({identifier, 1000031} if village == "home" else {identifier})
    )
    return replace(c, definitions=definitions, coverage=((village, hall, True),))


def hall_rows(c, village, hall, timer, weapon):
    identifier = 1000001 if village == "home" else 1000034
    r = row(identifier, hall, timer=timer)
    r.update(
        section="buildings" if village == "home" else "buildings2", details_json=json.dumps(weapon)
    )
    rows = [r]
    for d in c.definitions:
        if (
            d.data_id == 1000031
            and d.branch == "level"
            and dict(d.counts).get(hall, 0)
            and hall < 17
        ):
            rows.append(row(d.data_id, max(t.target for t in d.transitions if t.hall <= hall)))
    return tuple(rows)


def profile_bytes(raw):
    return json.dumps({"tag": "#P0LYQ2", "name": "Synthetic", **raw}).encode()


@pytest.mark.parametrize(
    "village,hall",
    [("home", 1), ("home", 11), ("home", 13), ("home", 17), ("builder", 2), ("builder", 9)],
)
@pytest.mark.parametrize("timer", [0, 60])
def test_real_hall_promotion_keeps_current_scope(village, hall, timer):
    c = hall_model(village, hall)
    section = "buildings" if village == "home" else "buildings2"
    d = next(d for d in c.definitions if d.branch == "level")
    weapon = next((x for x in c.definitions if x.branch == "weapon" and x.phase_hall == hall), None)
    details = (
        {"weapon": max(t.target for t in weapon.transitions if t.hall <= hall)} if weapon else {}
    )
    r = row(d.data_id, hall, timer=timer)
    r.update(section=section, details_json=json.dumps(details))
    p = project(
        c,
        village,
        hall,
        hall_rows(c, village, hall, timer, details),
        frozenset({section}),
        observation_consistent=True,
        level_progress=True,
    )
    assert p.progress.exact_percent == 100 and p.progress.full_selected_scope
    assert next(o for o in p.objects if o.branch == "level").active_target == hall + 1
    assert f"{d.key}:{hall + 1}" not in dict(p.completed)


@pytest.mark.parametrize("change", ["no-next", "weapon", "conflict"])
def test_hall_promotion_does_not_certify_unknown_activity(change):
    c = hall_model("home", 13)
    details = {"weapon": 1}
    if change == "no-next":
        c = replace(
            c,
            definitions=tuple(
                replace(
                    d,
                    transitions=tuple(t for t in d.transitions if t.target <= 13),
                    consumes=tuple(rule for rule in d.consumes if rule.target <= 13),
                )
                if d.branch == "level"
                else d
                for d in c.definitions
                if d.phase_hall is None or d.phase_hall <= 13
            ),
        )
    if change == "weapon":
        details = {"weapon": 0}
    r = row(1000001, 13, timer=0)
    r["details_json"] = json.dumps(details)
    p = project(
        c,
        "home",
        13,
        hall_rows(c, "home", 13, 0, details),
        frozenset({"buildings"}),
        observation_consistent=change != "conflict",
        level_progress=True,
    )
    assert p.progress.exact_percent is None and not p.progress.full_selected_scope


def test_maximum_defense_timer_remains_uncertain_and_branches_are_not_extra_maxed_objects():
    assert (
        calculate([record(2, timer=0), record(2, 2)], level_progress=True).progress.exact_percent
        is None
    )
    p = calculate(
        [record(2, 2, details_json='{"supercharge":2}')],
        catalogue=supercharge_catalogue(),
        level_progress=True,
    )
    assert sum(fact(p)["observed_progress"]["maxed"].values()) == 2


def test_legacy_consumed_summary_is_unknown_not_clamped_or_crashing():
    p = project(
        model(),
        "home",
        2,
        (row(1000085, 1, 2),),
        frozenset({"buildings"}),
        observation_consistent=True,
        level_progress=True,
    )
    value = fact(p)
    value["observed_progress"].pop("maxed_schema")
    value["observed_progress"]["maxed"] = {"defenses": 6}
    summary = observed_progress(SimpleNamespace(payload=value, source_at=NOW), True)
    assert summary.completed == 2 and summary.maxed == () and not summary.maxed_known
    value["observed_progress"]["maxed_schema"] = "physical-v2"
    with pytest.raises(ValueError):
        observed_progress(SimpleNamespace(payload=value, source_at=NOW), True)


@pytest.mark.parametrize("missing", [{}, {"townHallLevel": 3}, {"townHallLevel": 3, "heroes": []}])
def test_partial_api_memory_keeps_actual_known_empty_and_version_boundaries(missing):
    c = catalogue(maximum=4)
    first = remember_high_water(counters(c, payload(3), NOW), None)
    parsed = json.loads(parse_profile(profile_bytes(missing), "#P0LYQ2").payload_json)
    absent = remember_high_water(counters(c, parsed, NOW), first)
    assert not absent["villages"].get("home", {}).get("known", [])
    old = remember_high_water(counters(c, payload(2), NOW), absent)
    restored = remember_high_water(counters(c, payload(3), NOW), old)
    assert observed_delta(old["villages"]["home"], restored["villages"]["home"]).completed == ()
    new = remember_high_water(counters(c, payload(4), NOW), restored)
    assert observed_delta(restored["villages"]["home"], new["villages"]["home"]).completed == (
        ("hero:4", 1),
    )
    switched = remember_high_water(counters(catalogue("different", maximum=4), {}, NOW), restored)
    assert switched["memory"] == {}


@pytest.mark.parametrize("new_level", [3, 4])
async def test_poll_persist_reload_missing_and_recovery(workflow, new_level):
    imports, account, clock = workflow
    client = FakeClient()
    for raw in (payload(3), {}, payload(2), payload(new_level)):
        # A new worker instance on every pass exercises restart/persisted memory.
        sync = ProfileSync(imports.ownership, client, catalogue=catalogue(maximum=4))
        client.data = profile_bytes(raw)
        assert await sync.request(ACTOR, account.link_id, account.generation)
        await sync.run()
        clock[0] += timedelta(minutes=10)
    async with imports.ownership.factory() as session:
        memory = await session.get(VillageProfileMemory, (account.account_id, "synthetic-v1"))
        assert ["hero:3", 1] in memory.progress["memory"]["home"]
        rows = (
            await session.scalars(select(VillageProfileFact).order_by(VillageProfileFact.id))
        ).all()
        missing = await session.get(VillageProfileHistoryPoint, rows[1].id)
        assert len(rows) == 4 and missing.progress["villages"] == {}
    async with ProfileHistoryService(imports.ownership).page(
        ACTOR, account.link_id, account.generation, "home", "synthetic-v1"
    ) as history:
        assert history.changes[0].change.completed == (() if new_level == 3 else (("hero:4", 1),))
        assert history.changes[1].change.regressions == ("hero",)


@pytest.mark.parametrize("village", ["home", "builder"])
@pytest.mark.parametrize("quality", ["full", "partial", "conflict"])
async def test_real_hall_facade_card_and_fact_agree(workflow, tmp_path, village, quality):
    imports, account, _ = workflow
    hall = 13 if village == "home" else 9
    c = hall_model(village, hall)
    imports.catalogue = c
    exported = json.loads(data(hall, 0, NOW))
    for section in REQUIRED[village]:
        exported[section] = []
    section = "buildings" if village == "home" else "buildings2"
    exported[section] = [
        {
            "data": r["data_id"],
            "lvl": r["level"],
            **json.loads(r["details_json"]),
            **({"timer": r["timer"]} if r["timer"] is not None else {}),
        }
        for r in hall_rows(c, village, hall, 0, {"weapon": 1} if village == "home" else {})
    ]
    if quality == "partial":
        exported.pop("pets" if village == "home" else "traps2")
    await accept(imports, account, json.dumps(exported))
    if quality == "conflict":
        exported[section][0]["lvl"] -= 1
        await accept(imports, account, json.dumps(exported))
    async with VillageFacade(imports.ownership, c).view(
        ACTOR, account.link_id, account.generation, village
    ) as view:
        if quality == "full":
            assert view.full is True and view.exact_percent == "100.00%"
            assert "100.00%" in view_text(view)
            assert fact(view.projection)["full"] is True
            hall_category = next(
                d.category
                for d in c.definitions
                if d.data_id == (1000001 if village == "home" else 1000034) and d.branch == "level"
            )
            assert fact(view.projection)["observed_progress"]["maxed"][hall_category] == 1
        else:
            assert view.exact_percent is None and view.full is not True
        destination = Path(os.environ.get("VILLAGE_QA_DIR", str(tmp_path)))
        (destination / f"facade-{village}-{quality}.png").write_bytes(render_card(view))
