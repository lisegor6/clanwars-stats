import json
from dataclasses import replace

import pytest

from app.village.canonical import Catalogue, Definition, Requirement, Transition
from scripts.primary_research import apply_primary_companions
from scripts.primary_special import (
    apply_primary_crafting_station,
    apply_primary_gear_values,
    apply_primary_guardians,
    apply_primary_modules,
    apply_primary_supercharge,
)


def gear_fixture(monkeypatch, tmp_path):
    parent = Definition(
        "1000008",
        1000008,
        "home",
        "buildings",
        "defense",
        "Synthetic",
        "level",
        ((1, 1),),
        tuple(Transition(i, 1, (("gold", 10),), 10, "builders") for i in range(1, 8)),
        ("synthetic",),
    )
    gear = replace(
        parent,
        key="1000008:gear",
        branch="gear_up",
        transitions=(
            Transition(
                1,
                1,
                (("gold", 999),),
                99,
                "master_builder",
                requirements=(Requirement("1000008", 7),),
                kind="gear_up",
                locks=("master_builder",),
            ),
        ),
        issues=("Keep external occupancy gap",),
    )
    tables = [
        {
            "name": "PrimaryCannon",
            "id": "1000008",
            "rows": [
                {
                    "BuildingLevel": "1",
                    "GearUpBuilding": "PrimaryDouble",
                    "GearUpLevelRequirement": "3",
                    "GearUpResource": "Gold",
                    "GearUpCost": "0",
                    "GearUpTime": "0",
                },
                {"BuildingLevel": "7", "GearUpCost": "1000000", "GearUpTime": "2880"},
                {"BuildingLevel": "8", "GearUpCost": "", "GearUpTime": ""},
            ],
        },
        {"name": "PrimaryDouble", "id": "1000041", "rows": []},
    ]
    monkeypatch.setattr("scripts.primary_special.groups", lambda *_: tables)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    "buildings": {
                        "url": "https://game-assets.clashofclans.com/"
                        + "a" * 40
                        + "/logic/buildings.csv",
                        "csv_sha256": "b" * 64,
                    }
                }
            }
        )
    )
    return Catalogue("synthetic", (parent, gear), ()), tables


def test_gear_values_bind_numeric_parent_and_explicit_required_level(monkeypatch, tmp_path):
    c, tables = gear_fixture(monkeypatch, tmp_path)
    tables.reverse()
    result, revised = apply_primary_gear_values(c, tmp_path)
    assert revised == ("1000008:gear",)
    gear = result.definitions[1]
    assert gear.transitions[0].resources == (("gold", 1000000),)
    assert gear.transitions[0].seconds == 172800
    assert gear.issues == ("Keep external occupancy gap",)


@pytest.mark.parametrize("field", ["GearUpCost", "GearUpTime"])
def test_blank_gear_operation_is_unknown_not_previous_level_zero(monkeypatch, tmp_path, field):
    c, tables = gear_fixture(monkeypatch, tmp_path)
    tables[0]["rows"][1][field] = ""
    result, _ = apply_primary_gear_values(c, tmp_path)
    operation = result.definitions[1].transitions[0]
    assert (operation.resources if field == "GearUpCost" else operation.seconds) is None


@pytest.mark.parametrize("fault", ["counterpart", "level", "duplicate", "missing_parent_level"])
def test_changed_gear_identity_or_schema_fails_closed(monkeypatch, tmp_path, fault):
    c, tables = gear_fixture(monkeypatch, tmp_path)
    if fault == "counterpart":
        tables[1]["id"] = "1000044"
    elif fault == "level":
        tables[0]["rows"][0]["GearUpLevelRequirement"] = "4"
    elif fault == "duplicate":
        tables.append(tables[0])
    else:
        tables[0]["rows"].pop(1)
    with pytest.raises(ValueError):
        apply_primary_gear_values(c, tmp_path)


def fixture(monkeypatch, tmp_path, branch="module"):
    identifier = 102000001 if branch == "module" else 28000000
    kind = "crafted_module" if branch == "module" else "hero"
    d = Definition(
        str(identifier),
        identifier,
        "home",
        "buildings" if branch == "module" else "heroes",
        "crafted" if branch == "module" else "hero",
        "Synthetic",
        branch,
        ((1, 1), (2, 1)),
        (
            Transition(1, 1, (("elixir", 0),), 0, None, kind="unlock"),
            Transition(
                2,
                2,
                (("elixir", 999),),
                99,
                "builders",
                kind=kind,
                locks=("crafted:synthetic",) if branch == "module" else (),
            ),
        ),
        ("synthetic-publisher",),
        ("Explicit draft phase",) if branch == "module" else (),
    )
    draft = Catalogue("synthetic", (d,), (("home", 1, False), ("home", 2, False)))
    tables = {
        "seasonal_defense_modules": [
            {
                "name": "InternalDifferentName",
                "rows": [
                    {
                        "TID": "TID_SYNTHETIC",
                        "TownHallLevel": "1",
                        "BuildCost": "0",
                        "BuildResource": "Elixir",
                        "BuildTimeD": "0",
                        "BuildTimeH": "0",
                        "BuildTimeM": "0",
                        "BuildTimeS": "0",
                    },
                    {
                        "TID": "",
                        "TownHallLevel": "2",
                        "BuildCost": "200",
                        "BuildResource": "",
                        "BuildTimeD": "0",
                        "BuildTimeH": "0",
                        "BuildTimeM": "2",
                        "BuildTimeS": "0",
                    },
                ],
            }
        ],
        "heroes": [
            {
                "name": "InternalDifferentName",
                "rows": [
                    {
                        "TID": "TID_SYNTHETIC",
                        "VisualLevel": "1",
                        "UpgradeResource": "Elixir",
                        "UpgradeCost": "200",
                        "UpgradeTimeH": "1",
                        "UpgradeTimeM": "",
                    },
                    {
                        "TID": "",
                        "VisualLevel": "2",
                        "UpgradeResource": "",
                        "UpgradeCost": "",
                        "UpgradeTimeH": "",
                        "UpgradeTimeM": "",
                    },
                ],
            }
        ],
        "pets": [],
        "buildings": [],
    }
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    name: {
                        "url": "https://game-assets.clashofclans.com/"
                        + "a" * 40
                        + "/logic/"
                        + name
                        + ".csv",
                        "csv_sha256": "b" * 64,
                    }
                    for name in tables
                }
            }
        )
    )
    monkeypatch.setattr("scripts.primary_special.groups", lambda _, name: tables[name])
    monkeypatch.setattr("scripts.primary_research.groups", lambda _, name: tables[name])
    module = {"_id": identifier, "TID": {"name": "TID_SYNTHETIC"}}
    feed = {
        "buildings": [{"seasonal_defenses": [{"modules": [module]}]}],
        "heroes": [module],
        "pets": [],
    }
    return draft, tables, feed


def test_module_binds_exact_tid_not_translated_name(monkeypatch, tmp_path):
    draft, _, feed = fixture(monkeypatch, tmp_path)
    result, changed = apply_primary_modules(draft, tmp_path, feed)
    assert changed == ("102000001",)
    row = result.definitions[0].transitions[1]
    assert row.resources == (("elixir", 200),) and row.seconds == 120
    assert row.locks == ("crafted:synthetic",)
    assert result.definitions[0].issues == draft.definitions[0].issues
    assert result.coverage == draft.coverage


def test_ambiguous_tid_cannot_pick_first_match(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path)
    tables["seasonal_defense_modules"].append(tables["seasonal_defense_modules"][0])
    with pytest.raises(ValueError, match="ambiguous"):
        apply_primary_modules(draft, tmp_path, feed)


def test_module_missing_level_cannot_shift_prices(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path)
    tables["seasonal_defense_modules"][0]["rows"].pop()
    with pytest.raises(ValueError, match="sequence"):
        apply_primary_modules(draft, tmp_path, feed)


def test_module_missing_price_remains_unknown(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path)
    tables["seasonal_defense_modules"][0]["rows"][1]["BuildCost"] = ""
    result, _ = apply_primary_modules(draft, tmp_path, feed)
    assert result.definitions[0].transitions[1].resources is None


def test_hero_next_level_price_does_not_charge_initial_unlock(monkeypatch, tmp_path):
    draft, _, feed = fixture(monkeypatch, tmp_path, "level")
    result, changed = apply_primary_companions(draft, tmp_path, feed)
    assert changed == ("28000000",)
    assert result.definitions[0].transitions[0] == draft.definitions[0].transitions[0]
    row = result.definitions[0].transitions[1]
    assert row.resources == (("elixir", 200),) and row.seconds == 3600
    assert row.queue == "builders"


def test_secondary_and_deprecated_forms_do_not_create_duplicate_pet(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path, "level")
    for flag in ("Deprecated", "IsSecondaryTroop"):
        tables["heroes"].append(
            {"name": "NotAnotherHero", "rows": [{"TID": "TID_SYNTHETIC", flag: "TRUE"}]}
        )
    result, _ = apply_primary_companions(draft, tmp_path, feed)
    assert len(result.definitions) == 1


def test_unfiltered_duplicate_companion_is_rejected(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path, "level")
    tables["heroes"].append(tables["heroes"][0])
    with pytest.raises(ValueError, match="ambiguous"):
        apply_primary_companions(draft, tmp_path, feed)


def test_reordered_explicit_hero_levels_do_not_change_prerequisite_binding(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path, "level")
    before, _ = apply_primary_companions(draft, tmp_path, feed)
    rows = tables["heroes"][0]["rows"]
    # Entity metadata stays on its initial CSV row; operation rows remain bound
    # to explicit levels, not positional lookups. Row order is not a price ID.
    rows[0]["VisualLevel"], rows[1]["VisualLevel"] = "2", "1"
    rows[0]["UpgradeCost"], rows[1]["UpgradeCost"] = "", "200"
    rows[0]["UpgradeTimeH"], rows[1]["UpgradeTimeH"] = "", "1"
    after, _ = apply_primary_companions(draft, tmp_path, feed)
    assert before.definitions[0].transitions == after.definitions[0].transitions


def test_pet_queue_is_not_a_builder_slot(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path, "level")
    d = draft.definitions[0]
    draft = replace(
        draft,
        definitions=(replace(d, key="73000000", data_id=73000000, category="pet", section="pets"),),
    )
    feed["pets"], feed["heroes"] = [{"_id": 73000000, "TID": {"name": "TID_SYNTHETIC"}}], []
    tables["pets"], tables["heroes"] = tables["heroes"], []
    for row in tables["pets"][0]["rows"]:
        row["TroopLevel"] = row.pop("VisualLevel")
    result, _ = apply_primary_companions(draft, tmp_path, feed)
    assert result.definitions[0].transitions[1].queue == "pets"


def builder_hero_fixture(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path, "level")
    hero = replace(
        draft.definitions[0],
        key="28000005",
        data_id=28000005,
        village="builder",
        counts=((8, 1),),
        transitions=(Transition(15, 8, (("builder_elixir", 2500000),), 0, None),),
    )
    altar = Definition(
        "1000080",
        1000080,
        "builder",
        "buildings2",
        "building",
        "Synthetic altar",
        "level",
        ((8, 1),),
        (Transition(1, 8, (("builder_elixir", 2500000),), 0, None),),
        ("synthetic-primary",),
        ("Первичный источник: требуется сверка условий уровня 1.", "Retain unrelated issue"),
    )
    tables["heroes"] = [
        {
            "name": "Copter",
            "rows": [
                {
                    "TID": "TID_SYNTHETIC",
                    "VisualLevel": "15",
                    "VillageType": "1",
                    "RequiredTownHallLevel": "8",
                }
            ],
        }
    ]
    tables["buildings"] = [
        {
            "id": "1000080",
            "name": "CopterAltar",
            "rows": [
                {
                    "IsHeroBarrack": "TRUE",
                    "VillageType": "1",
                    "HeroType": "Copter",
                    "TownHallLevel": "5",
                }
            ],
        }
    ]
    feed["heroes"][0]["_id"] = 28000005
    return (
        replace(draft, definitions=(hero, altar), coverage=(("builder", 8, False),)),
        tables,
        feed,
    )


def test_builder_hero_acquisition_paid_only_by_altar(monkeypatch, tmp_path):
    draft, _, feed = builder_hero_fixture(monkeypatch, tmp_path)
    result, _ = apply_primary_companions(draft, tmp_path, feed)
    hero, altar = result.definitions
    assert len(hero.transitions) == 1 and hero.transitions[0].target == 15
    unlock = hero.transitions[0]
    assert unlock.kind == "unlock" and unlock.resources == () and unlock.seconds == 0
    assert unlock.requirements == (Requirement("1000080", 1),)
    assert altar.transitions[0].resources == (("builder_elixir", 2500000),)
    assert altar.transitions[0].hall == 8
    assert altar.issues == ("Retain unrelated issue",)


@pytest.mark.parametrize("failure", ["missing", "duplicate", "unknown_gate", "wrong_gate"])
def test_builder_hero_acquisition_requires_explicit_unique_proof(monkeypatch, tmp_path, failure):
    draft, tables, feed = builder_hero_fixture(monkeypatch, tmp_path)
    if failure == "missing":
        tables["buildings"] = []
    elif failure == "duplicate":
        tables["buildings"] *= 2
    elif failure == "unknown_gate":
        tables["heroes"][0]["rows"][0]["RequiredTownHallLevel"] = ""
    else:
        tables["heroes"][0]["rows"][0]["RequiredTownHallLevel"] = "9"
    with pytest.raises(ValueError):
        apply_primary_companions(draft, tmp_path, feed)


def supercharge_fixture(monkeypatch, tmp_path):
    draft, tables, _ = fixture(monkeypatch, tmp_path)
    d = replace(draft.definitions[0], branch="supercharge", key="102000001:sc")
    tables["buildings"] = [
        {
            "id": str(d.data_id),
            "name": "Parent",
            "rows": [
                {"MiniLevels": "Referenced", "VillageType": ""},
            ],
        }
    ]
    tables["mini_levels"] = [
        {
            "name": "Referenced",
            "rows": [
                {
                    "TargetBuilding": "Parent",
                    "Level": str(level),
                    "RequiredTownHallLevel": str(level),
                    "BuildResource": "Gold",
                    "BuildCost": str(level * 10),
                    "BuildTimeD": "0",
                    "BuildTimeH": "0",
                    "BuildTimeM": "0",
                    "BuildTimeS": "5",
                }
                for level in (1, 2)
            ],
        }
    ]
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["files"]["mini_levels"] = manifest["files"]["seasonal_defense_modules"]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return replace(draft, definitions=(d,)), tables


def test_supercharge_uses_explicit_reference_not_unused_table_rows(monkeypatch, tmp_path):
    draft, tables = supercharge_fixture(monkeypatch, tmp_path)
    tables["mini_levels"].append(
        {
            "name": "Unused",
            "rows": [{"TargetBuilding": "Other", "Level": "1", "RequiredTownHallLevel": "100"}],
        }
    )
    result, revised = apply_primary_supercharge(draft, tmp_path, tmp_path)
    assert revised == ("102000001:sc",)
    assert result.definitions[0].transitions[1].resources == (("gold", 20),)
    assert result.definitions[0].transitions[1].seconds == 5
    assert len(result.definitions) == 1


@pytest.mark.parametrize("identifier", [1000015, 1000077])
def test_dated_official_th18_gate_overrides_only_announced_numeric_parents(
    monkeypatch, tmp_path, identifier
):
    draft, tables = supercharge_fixture(monkeypatch, tmp_path)
    d = draft.definitions[0]
    d = replace(
        d,
        data_id=identifier,
        counts=((17, 0), (18, 1)),
        transitions=tuple(replace(t, hall=18) for t in d.transitions),
        issues=("Other unreviewed mechanics",),
    )
    tables["buildings"][0]["id"] = str(identifier)
    for row in tables["mini_levels"][0]["rows"]:
        row["RequiredTownHallLevel"] = "17"
    result, _ = apply_primary_supercharge(replace(draft, definitions=(d,)), tmp_path, tmp_path)
    revised = result.definitions[0]
    assert [t.hall for t in revised.transitions] == [18, 18]
    assert revised.issues == ("Other unreviewed mechanics",)
    assert any(p.endswith("/august-update-3/") for p in revised.provenance)
    tables["mini_levels"][0]["rows"][1]["RequiredTownHallLevel"] = "19"
    with pytest.raises(ValueError, match="TH18"):
        apply_primary_supercharge(replace(draft, definitions=(d,)), tmp_path, tmp_path)


@pytest.mark.parametrize(
    "fault", ["parent", "reference", "target", "duplicate", "parent_duplicate"]
)
def test_supercharge_invalid_reference_fails_closed(monkeypatch, tmp_path, fault):
    draft, tables = supercharge_fixture(monkeypatch, tmp_path)
    if fault == "parent":
        tables["buildings"] = []
    elif fault == "reference":
        tables["buildings"][0]["rows"].append({"MiniLevels": "Other"})
    elif fault == "target":
        tables["mini_levels"][0]["rows"][0]["TargetBuilding"] = "Other"
    elif fault == "duplicate":
        tables["mini_levels"] *= 2
    else:
        tables["buildings"] *= 2
    with pytest.raises(ValueError):
        apply_primary_supercharge(draft, tmp_path, tmp_path)


def test_crafting_station_container_is_not_a_paid_permanent_building(monkeypatch, tmp_path):
    draft, tables = supercharge_fixture(monkeypatch, tmp_path)
    station = replace(draft.definitions[0], key="1000097", data_id=1000097, branch="level")
    draft = replace(draft, definitions=(station,))
    tables["buildings"] = [
        {
            "id": "1000097",
            "rows": [
                {
                    "BuildingLevel": "1",
                    "TownHallLevel": "17",
                    "SeasonalDefense": "TRUE",
                    "BuildResource": "Gold",
                    "BuildCost": "0",
                    "BuildTimeD": "0",
                    "BuildTimeH": "0",
                    "BuildTimeM": "0",
                    "BuildTimeS": "0",
                }
            ],
        }
    ]
    result = apply_primary_crafting_station(draft, tmp_path)
    assert result.definitions[0].classification == "seasonal_non_upgradeable"
    assert result.definitions[0].transitions == () and result.definitions[0].counts == ()
    tables["buildings"][0]["rows"][0]["BuildCost"] = "10"
    with pytest.raises(ValueError, match="acquisition"):
        apply_primary_crafting_station(draft, tmp_path)


def guardian_fixture(monkeypatch, tmp_path):
    draft, tables, feed = fixture(monkeypatch, tmp_path, "level")
    guardian = replace(
        draft.definitions[0],
        key="107000008",
        data_id=107000008,
        category="guardian",
        section="guardians",
        counts=((18, 1),),
        transitions=tuple(replace(t, hall=18) for t in draft.definitions[0].transitions),
    )
    tables["guardians"] = [
        {
            "name": "NotEnglishName",
            "rows": [
                {"Level": "1", "TID": "TID_SYNTHETIC", "UpgradeData": "ExactReference"},
                {"Level": "", "CharacterLevels": "2"},
            ],
        }
    ]
    tables["upgrade_data"] = [
        {
            "name": "ExactReference",
            "rows": [
                {
                    "UpgradeLevel": "1",
                    "UpgradeType": "Building",
                    "UpgradeResource": "Elixir",
                    "UpgradeCost": "1234",
                    "UpgradeTimeDays": "0",
                    "UpgradeTimeHours": "0",
                    "UpgradeTimeMinutes": "0",
                    "UpgradeTimeSeconds": "45",
                }
            ],
        }
    ]
    feed["guardians"] = [
        {"_id": 107000008, "TID": {"name": "TID_SYNTHETIC"}, "levels": [{"level": 1}, {"level": 2}]}
    ]
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    for table in ("guardians", "upgrade_data"):
        manifest["files"][table] = manifest["files"]["heroes"]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return replace(draft, definitions=(guardian,), coverage=(("home", 18, False),)), tables, feed


def test_guardian_price_binds_source_level_and_preserves_free_initial_unlock(monkeypatch, tmp_path):
    draft, _, feed = guardian_fixture(monkeypatch, tmp_path)
    result, changed = apply_primary_guardians(draft, tmp_path, feed)
    assert changed == ("107000008",)
    assert result.definitions[0].transitions[0] == draft.definitions[0].transitions[0]
    upgrade = result.definitions[0].transitions[1]
    assert upgrade.resources == (("elixir", 1234),) and upgrade.seconds == 45
    assert upgrade.queue == "builders"


@pytest.mark.parametrize(
    "fault",
    ["tid", "reference", "level", "combat_level", "source_level", "deprecated", "duplicate"],
)
def test_guardian_ambiguous_or_unproven_source_fails_closed(monkeypatch, tmp_path, fault):
    draft, tables, feed = guardian_fixture(monkeypatch, tmp_path)
    first = tables["guardians"][0]["rows"][0]
    if fault == "tid":
        feed["guardians"][0]["TID"]["name"] = "Other"
    elif fault == "reference":
        first["UpgradeData"] = "Other"
    elif fault == "level":
        first["Level"] = "2"
    elif fault == "combat_level":
        tables["guardians"][0]["rows"][1]["CharacterLevels"] = "99"
    elif fault == "source_level":
        tables["upgrade_data"][0]["rows"][0]["UpgradeLevel"] = "2"
    elif fault == "deprecated":
        first["Deprecated"] = "TRUE"
    else:
        tables["guardians"] *= 2
    with pytest.raises(ValueError):
        apply_primary_guardians(draft, tmp_path, feed)
