"""Synthetic source contracts; compilation is not game-data approval."""

import json
from copy import deepcopy
from dataclasses import replace

import pytest

from app.village.canonical import project
from app.village.catalogue import decode, encode
from scripts.build_village_catalogue import compile_candidate, compile_helpers, compile_modules

MANIFEST = {"commit": "a" * 40, "files": {"feed.json": {"sha256": "b" * 64}}}


def source():
    return {
        "dataId": 1000042,
        "name": "Synthetic camp",
        "category": "army-building",
        "levels": [{"level": 1}],
        "instances": [
            {
                "instance": 1,
                "builderHallRequired": 1,
                "buildCost": 0,
                "buildCostResource": "Builder Elixir",
                "buildTime": {"seconds": 0},
            },
            {
                "instance": 2,
                "builderHallRequired": 2,
                "buildCost": 100,
                "buildCostResource": "Builder Elixir",
                "buildTime": {"seconds": 10},
            },
        ],
        "availablePerBuilderHall": [
            {"builderHallLevel": h, "count": 1 if h == 1 else 2} for h in range(1, 11)
        ],
    }


def compile(item):
    return compile_candidate([("data/builder/army-buildings/camp.json", b"", item)], MANIFEST)


def test_ordinal_source_prices_are_not_fabricated_level_upgrades():
    catalogue, gaps = compile(source())
    assert not gaps
    d = catalogue.definitions[0]
    assert d.section == "buildings2" and len(d.transitions) == 1
    assert [t.resources for t in d.instances] == [
        (("builder_elixir", 0),),
        (("builder_elixir", 100),),
    ]
    assert decode(encode(catalogue)) == catalogue
    assert all(accepted is False for _, _, accepted in catalogue.coverage)


def test_semantic_adapter_or_price_change_changes_version_with_same_source_manifest():
    original, _ = compile(source())
    altered = source()
    altered["instances"][1]["buildCost"] = 101
    changed, _ = compile(altered)
    assert changed.version != original.version
    assert compile(deepcopy(altered))[0] == changed


def test_merge_review_gate_uses_explicit_first_merge_hall_not_global_warning():
    item = source()
    item["availablePerBuilderHall"][-1]["countAfterMerges"] = 1
    c, _ = compile(item)
    d = c.definitions[0]
    assert not d.issues
    assert d.hall_issues == (
        (10, "Обязательная lineage объединённых зданий ещё не нормализована."),
    )
    assert not d.issues_at(9)
    assert d.issues_at(10)
    assert decode(encode(c)) == c


def test_explicit_unlock_proves_locked_halls_but_does_not_fill_interior_count_gaps():
    item = {
        "dataId": 1000027,
        "name": "Synthetic locked tower",
        "category": "defense",
        "availablePerTownHall": [
            {"townHallLevel": 3, "count": 1},
            {"townHallLevel": 5, "count": 2},
        ],
        "levels": [
            {
                "level": 1,
                "townHallRequired": 3,
                "buildCost": 10,
                "buildCostResource": "Gold",
                "buildTime": {"seconds": 1},
            }
        ],
    }
    c, _ = compile_candidate([("data/home/defenses/tower.json", b"", item)], MANIFEST)
    assert dict(c.definitions[0].counts) == {1: 0, 2: 0, 3: 1, 5: 2}
    locked = project(c, "home", 2, (), frozenset({"buildings"}), observation_consistent=True)
    assert not any("доступность/максимум" in issue for issue in locked.issues)
    unknown = project(c, "home", 4, (), frozenset({"buildings"}), observation_consistent=True)
    assert any("доступность/максимум" in issue for issue in unknown.issues)


def test_pet_unlock_and_later_facility_access_normalize_to_one_strongest_gate():
    facility = {
        "dataId": 1000068,
        "name": "Synthetic facility",
        "category": "army-building",
        "levels": [
            {
                "level": n,
                "townHallRequired": 14 if n == 1 else 15,
                "buildCost": 0,
                "buildCostResource": "Elixir",
                "buildTime": {"seconds": 0},
            }
            for n in range(1, 6)
        ],
    }
    pet = {
        "dataId": 73000000,
        "name": "Synthetic pet",
        "category": "pet",
        "petHouseLevelRequired": 1,
        "levels": [
            {
                "level": n,
                "townHallRequired": 14 if n == 1 else 15,
                "petHouseLevelRequired": 1 if n == 1 else 5,
                "upgradeCost": 0,
                "upgradeCostResource": "Dark Elixir",
                "upgradeTime": {"seconds": 0},
            }
            for n in (1, 2)
        ],
    }
    c, _ = compile_candidate(
        [
            ("data/home/army-buildings/facility.json", b"", facility),
            ("data/home/pets/pet.json", b"", pet),
        ],
        MANIFEST,
    )
    d = next(d for d in c.definitions if d.data_id == 73000000)
    assert [(r.definition, r.target) for r in d.transitions[1].requirements] == [("1000068", 5)]


def test_supercharge_is_a_separate_branch_not_an_ordinary_level_or_parent_timer():
    item = {
        "dataId": 1000027,
        "name": "Synthetic tower",
        "category": "defense",
        "availablePerTownHall": [{"townHallLevel": h, "count": 1} for h in range(1, 19)],
        "levels": [
            {
                "level": 1,
                "townHallRequired": 1,
                "buildCost": 10,
                "buildCostResource": "Gold",
                "buildTime": {"seconds": 1},
            },
            {
                "level": 2,
                "townHallRequired": 2,
                "buildCost": 20,
                "buildCostResource": "Gold",
                "buildTime": {"seconds": 2},
            },
            {
                "level": 1,
                "townHallRequired": 2,
                "supercharge": True,
                "buildCost": 700,
                "buildCostResource": "Gold",
                "buildTime": {"seconds": 14},
            },
        ],
    }
    c, gaps = compile_candidate([("data/home/defenses/tower.json", b"", item)], MANIFEST)
    assert not gaps
    ordinary, sc = c.definitions
    assert [t.target for t in ordinary.transitions] == [1, 2]
    assert sc.branch == "supercharge" and sc.key == "1000027:sc"
    assert sc.transitions[0].resources == (("gold", 700),)
    assert sc.transitions[0].requirements[0].definition == ordinary.key
    record = {
        "section": "buildings",
        "data_id": 1000027,
        "count": 1,
        "level": 1,
        "timer": None,
        "details_json": "{}",
    }
    low = project(c, "home", 1, (record,), frozenset({"buildings"}), observation_consistent=True)
    assert not any("вне подтверждённого scope" in issue for issue in low.issues)
    assert len(low.objects) == 1
    high = project(
        c,
        "home",
        2,
        (dict(record, level=2, timer=10),),
        frozenset({"buildings"}),
        observation_consistent=True,
    )
    pending = next(s for s in high.work if s.kind == "supercharge")
    assert pending.state == "unknown" and pending.payment_confirmed is None
    assert decode(encode(c)) == c


def test_invalid_ordinal_source_does_not_get_silently_renumbered():
    item = source()
    item["instances"][1]["instance"] = 3
    with pytest.raises(ValueError, match="ordinals"):
        compile(item)


def test_weapon_phases_do_not_inherit_or_regress_after_hall_promotion():
    item = {
        "dataId": 1000001,
        "name": "Synthetic hall",
        "category": "hall",
        "levels": [
            {
                "level": h,
                "buildCost": 0,
                "buildCostResource": "Gold",
                "buildTime": {"seconds": 0},
                "weapon": {
                    "name": "Synthetic weapon",
                    "levels": [
                        {
                            "level": 1,
                            "buildCost": 0,
                            "buildCostResource": "Gold",
                            "buildTime": {"seconds": 0},
                        },
                        {
                            "level": 2,
                            "buildCost": h * 100,
                            "buildCostResource": "Gold",
                            "buildTime": {"seconds": h},
                        },
                    ],
                },
            }
            for h in (1, 2)
        ],
    }
    candidate, gaps = compile_candidate([("data/home/town-hall/hall.json", b"", item)], MANIFEST)
    assert not gaps
    # Synthetic oracle approval is not production source approval.
    c = replace(
        candidate,
        issues=(),
        coverage=(("home", 1, True), ("home", 2, True)),
        definitions=tuple(replace(d, issues=()) for d in candidate.definitions),
    )
    c.validate()

    def snapshot(hall, weapon, timer=None):
        return project(
            c,
            "home",
            hall,
            (
                {
                    "section": "buildings",
                    "data_id": 1000001,
                    "count": 1,
                    "level": hall,
                    "timer": timer,
                    "details_json": json.dumps({"weapon": weapon}),
                },
            ),
            frozenset({"buildings"}),
            observation_consistent=True,
        )

    first = snapshot(1, 2)
    assert first.progress.full_selected_scope
    promoted = snapshot(2, 1)
    assert promoted.progress.completed == 3 and promoted.progress.total == 4
    assert "1000001:weapon:1:2" not in promoted.known_keys
    assert not any("вне подтверждённого scope" in issue for issue in promoted.issues)
    pending = snapshot(2, 1, timer=5)
    assert any("активная работа вне текущего scope" in issue for issue in pending.issues)
    assert decode(encode(c)) == c


def test_module_target_price_caps_and_exclusive_defense_slot_are_separate_fields():
    feed = {
        "buildings": [
            {
                "_id": 1000097,
                "seasonal_defenses": [
                    {
                        "_id": 103000011,
                        "name": "Synthetic defense",
                        "modules": [
                            {
                                "_id": 102000033,
                                "name": "Synthetic module",
                                "upgrade_resource": "Gold",
                                "levels": [
                                    {
                                        "level": 1,
                                        "required_townhall": 11,
                                        "build_cost": 0,
                                        "build_time": 0,
                                    },
                                    {
                                        "level": 2,
                                        "required_townhall": 12,
                                        "build_cost": 100,
                                        "build_time": 60,
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }
    d = compile_modules(feed, MANIFEST)[0]
    assert d.branch == "module" and d.category == "crafted"
    assert dict(d.counts)[10] == 0 and dict(d.counts)[11] == 1
    assert d.transitions[1].resources == (("gold", 100),)
    assert d.transitions[1].hall == 12 and d.transitions[1].seconds == 60
    assert d.transitions[1].locks == ("crafted:103000011",)
    assert d.issues  # phase boundaries/acquisition have NOT been approved
    assert not any(c == "sparky_stones" for t in d.transitions for c, _ in t.resources)


def test_helper_publisher_identity_is_distinct_from_official_nonupgradeable_mechanics():
    feed = {
        "helpers": [
            {
                "_id": 93000002,
                "name": "Alchemist",
                "levels": [
                    {
                        "level": 1,
                        "required_townhall": 11,
                        "upgrade_cost": 100,
                        "boost_time_seconds": 4,
                    },
                    {
                        "level": 2,
                        "required_townhall": 12,
                        "upgrade_cost": 250,
                        "boost_time_seconds": 4,
                    },
                ],
            },
            {
                "_id": 93000003,
                "name": "Prospector",
                "levels": [
                    {"level": 1, "required_townhall": 10, "upgrade_cost": 100},
                    {"level": 2, "required_townhall": 10, "upgrade_cost": 250},
                ],
            },
        ]
    }
    alchemist, prospector = compile_helpers(feed, MANIFEST)
    assert alchemist.data_id == 93000002 and alchemist.name == "Alchemist"
    assert alchemist.transitions[1].resources == (("gems", 250),)
    assert alchemist.transitions[1].seconds == 0  # Owner confirms instant; NOT boost_time=4.
    assert alchemist.transitions[1].queue is None
    assert any("owner-confirmed" in source for source in alchemist.provenance)
    assert prospector.data_id == 93000003
    assert prospector.classification == "seasonal_non_upgradeable"
    assert prospector.transitions == prospector.counts == ()
    assert any("supercell.com" in evidence for evidence in prospector.provenance)


def test_changed_or_new_helper_mapping_needs_explicit_source_resolution():
    with pytest.raises(ValueError, match="identity"):
        compile_helpers({"helpers": [{"_id": 93000002, "name": "Prospector"}]}, MANIFEST)
