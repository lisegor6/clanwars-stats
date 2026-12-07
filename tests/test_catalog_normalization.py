"""Pure public-schema tests; synthetic values are never a real catalogue."""

import copy
import json
from pathlib import Path

import pytest

from scripts.catalog_adapters import (
    InvalidCatalogue,
    compare,
    cost,
    duration,
    feed_entities,
    pinned_entities,
)


def sources():
    return (
        [
            (
                "data/home/defenses/synthetic.json",
                {
                    "dataId": 1000027,
                    "name": "Inferno Tower",
                    "category": "defense",
                    "levels": [
                        {
                            "level": 12,
                            "buildCost": 100,
                            "buildCostResource": "Gold",
                            "buildTime": {"seconds": 60},
                            "townHallRequired": 18,
                        },
                        {
                            "level": 1,
                            "supercharge": True,
                            "buildCost": 10,
                            "buildCostResource": "Gold",
                            "buildTime": {"seconds": 5},
                            "townHallRequired": 18,
                        },
                    ],
                },
            )
        ],
        {
            "buildings": [
                {
                    "_id": 1000027,
                    "name": "Inferno Tower",
                    "village": "home",
                    "upgrade_resource": "Gold",
                    "levels": [
                        {
                            "level": 12,
                            "build_cost": 100,
                            "build_time": 60,
                            "required_townhall": 18,
                            "supercharge": {
                                "upgrade_resource": "Gold",
                                "levels": [
                                    {
                                        "level": 1,
                                        "build_cost": 10,
                                        "build_time": 5,
                                        "required_townhall": 18,
                                    }
                                ],
                            },
                        }
                    ],
                }
            ]
        },
    )


def test_source_specific_branches_preserve_ordinary_and_match_parent():
    a, b = sources()
    left = pinned_entities(a)
    right = feed_entities(b)
    assert left[1000027]["steps"] == right[1000027]["steps"]
    assert left[1000027]["ordinary_cap"] == right[1000027]["ordinary_cap"] == 12
    assert compare(left, right)["comparable_fields"] == {
        "cost": 2,
        "time": 2,
        "hall": 2,
        "resources": 2,
    }


@pytest.mark.parametrize("value", [None, {}, {"weeks": 2}, "2h", 1.5])
def test_unknown_time_not_zero(value):
    assert duration(value) is None


@pytest.mark.parametrize(
    "value", [0, {"seconds": 0}, {"days": 0, "hours": 0, "minutes": 0, "seconds": 0}]
)
def test_known_zero_time(value):
    assert duration(value) == 0


@pytest.mark.parametrize("value", [-1, {"seconds": -1}, {"days": True}, {"days": 2**63}])
def test_invalid_time(value):
    with pytest.raises(InvalidCatalogue):
        duration(value)


def test_different_currencies_not_equal_costs():
    a, b = sources()
    b["buildings"][0]["upgrade_resource"] = "Elixir"
    r = compare(pinned_entities(a), feed_entities(b))
    assert r["disagreements"]["resources"] == 1
    assert cost(10, "Gold or Elixir", "home") == {
        "mode": "alternative",
        "amounts": {"gold": 10, "elixir": 10},
    }
    assert cost(10, "Gold", "builder")["amounts"] == {"builder_gold": 10}
    assert cost(0, None, "home") is None


def test_missing_caps_levels_and_unknown_fields_visible():
    a, b = sources()
    b["buildings"][0]["levels"][0].update(level=13, supercharge=None)
    b["buildings"][0]["levels"][0].pop("build_time")
    r = compare(pinned_entities(a), feed_entities(b))
    record = r["level_sets_caps_counts"][0]
    assert record["pinned_cap"] == 12 and record["feed_cap"] == 13
    assert record["missing_in_pinned"] == [("ordinary", None, 13)]
    assert record["missing_in_feed"] == [("ordinary", None, 12), ("supercharge", 12, 1)]


@pytest.mark.parametrize(
    "identity",
    [
        (1000053, "Battle Machine Altar", "Battle Machine"),
        (1000080, "Battle Copter Altar", "Battle Copter"),
        (93000002, "Prospector", "Alchemist"),
    ],
)
def test_aliases_and_collision_never_silently_skipped(identity):
    identifier, one, two = identity
    a, b = sources()
    a[0][1].update(dataId=identifier, name=one)
    b["buildings"][0].update(_id=identifier, name=two)
    r = compare(pinned_entities(a), feed_entities(b))
    assert not r["comparable_fields"]
    assert r["skipped_entities_fields"][0]["id"] == identifier
    assert r["skipped_entities_fields"][0]["reason"] in (
        "identity_collision_unresolved",
        "building_vs_hero_semantics_unresolved",
    )


@pytest.mark.parametrize("source", ["pinned", "feed"])
def test_duplicate_entity_and_level_rejected(source):
    a, b = sources()
    if source == "pinned":
        with pytest.raises(InvalidCatalogue):
            pinned_entities(a + a)
        a[0][1]["levels"].append(copy.deepcopy(a[0][1]["levels"][0]))
        with pytest.raises(InvalidCatalogue):
            pinned_entities(a)
    else:
        with pytest.raises(InvalidCatalogue):
            feed_entities({"buildings": b["buildings"] * 2})
        b["buildings"][0]["levels"].append(copy.deepcopy(b["buildings"][0]["levels"][0]))
        with pytest.raises(InvalidCatalogue):
            feed_entities(b)


def test_both_villages_pets_and_empty_levels_have_explicit_status():
    a, b = sources()
    b["pets"] = [{"_id": 73000000, "name": "Synthetic pet", "levels": []}]
    b["buildings"].append(
        {"_id": 1000047, "name": "Synthetic hut", "village": "builderBase", "levels": []}
    )
    entities = feed_entities(b)
    assert entities[73000000]["category"] == "pets"
    assert entities[1000047]["village"] == "builder"
    assert entities[1000047]["ordinary_cap"] is None
    assert entities[1000047]["missing_level_status"] == "unknown_or_non_upgradeable"
    r = compare(pinned_entities(a), entities)
    assert (
        sum(row["reason"] == "entity_missing_in_pinned" for row in r["skipped_entities_fields"])
        == 2
    )


def test_missing_fields_are_reported_and_invalid_schema_does_not_drop_row():
    a, b = sources()
    b["buildings"][0]["levels"][0].pop("build_time")
    r = compare(pinned_entities(a), feed_entities(b))
    assert any(s.get("field") == "time" for s in r["skipped_entities_fields"])
    b["buildings"][0]["levels"][0]["supercharge"] = True
    with pytest.raises(InvalidCatalogue):
        feed_entities(b)
    a[0][1]["levels"][0]["supercharge"] = {"levels": []}
    with pytest.raises(InvalidCatalogue):
        pinned_entities(a)


def test_public_inferno_attached_branch_keeps_ordinary12():
    data = json.loads(Path("tests/fixtures/catalog_inferno12_public.json").read_text())
    left = pinned_entities([("data/home/defenses/inferno-tower.json", data["pinned"])])
    right = feed_entities({"buildings": [data["feed"]]})
    ordinary = next(s for s in right[1000027]["steps"] if s["branch"] == "ordinary")
    assert ordinary["level"] == 12
    assert (
        ordinary["scalar_cost"] == 26500000
        and ordinary["seconds"] == 1166400
        and ordinary["hall"] == 18
    )
    assert sum(s["branch"] == "supercharge" for s in right[1000027]["steps"]) == 2
    result = compare(left, right)
    assert result["comparison_by_branch"]["ordinary"] == {
        "cost": 1,
        "time": 1,
        "hall": 1,
        "resources": 1,
    }


def test_official_prospector_rule_does_not_assign_numeric_id():
    ledger = json.loads(Path("docs/village-catalog-resolution.json").read_text())
    rule = next(r for r in ledger["decisions"] if r["entity"] == "symbolic:Prospector")
    assert rule["numeric_id"] is None
    assert rule["canonical"]["upgrade_steps"] == []
    assert rule["canonical"]["gem_upgrade_cost"] == rule["canonical"]["upgrade_duration"] == 0
    assert rule["status"] == "mechanics_verified_numeric_identity_unresolved"


def test_owner_price_corroboration_is_scoped_and_never_rebinds_helper():
    ledger = json.loads(Path("docs/village-catalog-resolution.json").read_text())
    rules = {r["entity"]: r for r in ledger["decisions"]}
    assert rules[1000027]["canonical"] == {"gold": 4200000, "seconds": 432000}
    assert rules[1000071]["canonical"] == {"town_hall": 4, "elixir": 800000, "seconds": 86400}
    assert "owner_reported" in rules[1000027]["status"]
    assert "owner_reported" in rules[1000071]["status"]
    assert rules[93000002]["canonical"] is None
    assert rules[93000002]["status"] == "unresolved"
    assert ledger["catalogue_accepted"] is False
