"""Primary target-level prices, not catalogue completeness assertions."""

import json
from dataclasses import replace

import pytest

from app.village.canonical import Catalogue, Definition, Transition
from scripts.primary_buildings import (
    apply_builder_stage_unlocks,
    apply_primary_availability,
    apply_primary_buildings,
    apply_primary_camp_acquisitions,
    apply_primary_ordinary_gates,
    apply_primary_traps,
    apply_primary_weapons,
    apply_primary_worker_acquisitions,
    building_operations,
    natural_cell,
)


def entity():
    return {
        "id": "1000008",
        "rows": [
            {
                "BuildingLevel": str(level),
                "BuildCost": str(level * 100),
                "BuildResource": "Gold" if level == 1 else "",
                "BuildTimeD": "0",
                "BuildTimeH": "0",
                "BuildTimeM": "0",
                "BuildTimeS": str(level),
                "TownHallLevel": str(level),
                "VillageType": "",
            }
            for level in (1, 2)
        ],
    }


def catalogue():
    definition = Definition(
        "1000008",
        1000008,
        "home",
        "buildings",
        "defense",
        "Synthetic",
        "level",
        ((1, 1), (2, 1)),
        (
            Transition(1, 1, (("gold", 99),), 99, "builders"),
            Transition(2, 2, (("gold", 99),), 99, "builders"),
        ),
        ("synthetic-old-source",),
    )
    return Catalogue("synthetic", (definition,), (("home", 1, False), ("home", 2, False)))


def camp_fixture(monkeypatch, tmp_path, identifier=1000042):
    reinforcement = identifier == 1000049
    unlocks = (6, 9) if reinforcement else (1, 2)
    names = (
        (
            "REINFORCEMENT_CAMP_COST",
            "REINFORCEMENT_CAMP_BUILD_TIME_SECONDS",
            "BB Reinforcement Camp",
        )
        if reinforcement
        else ("TROOP_HOUSING_V2_COST", "TROOP_HOUSING_V2_BUILD_TIME_SECONDS", "BB Army Camp")
    )
    acquisitions = tuple(
        Transition(1, h, (("builder_elixir", 999),), 99, "builders", kind="construction")
        for h in unlocks
    )
    d = replace(
        catalogue().definitions[0],
        key=str(identifier),
        data_id=identifier,
        village="builder",
        section="buildings2",
        counts=tuple((h, sum(u <= h for u in unlocks)) for h in range(1, 11)),
        transitions=(replace(acquisitions[0], resources=()),),
        instances=acquisitions,
        issues=(
            "Цены получения отдельных экземпляров ещё не сверены с первичным источником.",
            "Keep other issue",
        ),
    )
    tables = {
        "globals": [
            {"name": names[0], "rows": [{"NumberArray": str(v)} for v in (0, 200)]},
            {"name": names[1], "rows": [{"NumberArray": str(v)} for v in (120, 300)]},
        ],
        "townhall_levels": [
            {"name": str(h), "rows": [{names[2]: str(ordinal)}]}
            for ordinal, h in enumerate(unlocks, 1)
        ],
    }
    monkeypatch.setattr("scripts.primary_buildings.groups", lambda _, name: tables[name])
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
    return Catalogue("synthetic", (d,), ()), tables


@pytest.mark.parametrize("identifier", [1000042, 1000049])
def test_primary_camp_arrays_are_ordinals_not_repeated_generic_level_purchase(
    monkeypatch, tmp_path, identifier
):
    c, _ = camp_fixture(monkeypatch, tmp_path, identifier)
    result, revised = apply_primary_camp_acquisitions(c, tmp_path)
    d = result.definitions[0]
    assert revised == (str(identifier),)
    assert d.transitions[0].resources == () and d.transitions[0].seconds == 0
    assert d.instances[1].resources == (("builder_elixir", 200),)
    assert d.instances[1].seconds == 300
    assert d.instances[0].seconds == (0 if identifier == 1000049 else 120)
    assert d.issues == ("Keep other issue",)
    assert all(accepted is False for _, _, accepted in result.coverage)


@pytest.mark.parametrize(
    "fault", ["duplicate_array", "missing_array", "short_array", "hall_count", "missing_hall"]
)
def test_camp_ordinal_ambiguity_is_not_silently_filled(monkeypatch, tmp_path, fault):
    c, tables = camp_fixture(monkeypatch, tmp_path)
    if fault == "duplicate_array":
        tables["globals"].append(tables["globals"][0])
    elif fault == "missing_array":
        tables["globals"].pop()
    elif fault == "short_array":
        tables["globals"][0]["rows"].pop()
    elif fault == "hall_count":
        tables["townhall_levels"][1]["rows"][0]["BB Army Camp"] = "3"
    else:
        tables["townhall_levels"].pop()
    with pytest.raises(ValueError):
        apply_primary_camp_acquisitions(c, tmp_path)


def test_camp_blank_operation_is_unknown_not_previous_ordinal_value(monkeypatch, tmp_path):
    c, tables = camp_fixture(monkeypatch, tmp_path)
    for entry in tables["globals"]:
        entry["rows"][1]["NumberArray"] = ""
    result, _ = apply_primary_camp_acquisitions(c, tmp_path)
    assert result.definitions[0].instances[1].resources is None
    assert result.definitions[0].instances[1].seconds is None


def availability_fixture(monkeypatch, tmp_path):
    rows = [
        {"name": str(h), "rows": [{"PrimaryTower": "1" if h == 1 else "2" if h == 3 else ""}]}
        for h in range(1, 19)
    ]
    identities = [{"name": "PrimaryTower", "id": "1000008", "rows": []}]
    tables = {"townhall_levels": rows, "buildings": identities, "traps": []}
    monkeypatch.setattr("scripts.primary_buildings.groups", lambda _, name: tables[name])
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    "townhall_levels": {
                        "url": "https://game-assets.clashofclans.com/"
                        + "a" * 40
                        + "/logic/townhall_levels.csv",
                        "csv_sha256": "b" * 64,
                    }
                }
            }
        )
    )
    return tables


def test_primary_availability_carries_only_count_changes_by_explicit_hall_and_identity(
    monkeypatch, tmp_path
):
    tables = availability_fixture(monkeypatch, tmp_path)
    tables["townhall_levels"].reverse()
    result, revised = apply_primary_availability(catalogue(), tmp_path)
    assert revised == ("1000008",)
    counts = dict(result.definitions[0].counts)
    assert counts[1] == counts[2] == 1 and counts[3] == counts[18] == 2
    assert result.definitions[0].transitions == catalogue().definitions[0].transitions


@pytest.mark.parametrize(
    "fault", ["missing_hall", "duplicate_hall", "duplicate_identity", "invalid_change"]
)
def test_primary_availability_rejects_incomplete_or_ambiguous_change_tables(
    monkeypatch, tmp_path, fault
):
    tables = availability_fixture(monkeypatch, tmp_path)
    if fault == "missing_hall":
        tables["townhall_levels"].pop()
    elif fault == "duplicate_hall":
        tables["townhall_levels"].append(tables["townhall_levels"][0])
    elif fault == "duplicate_identity":
        tables["buildings"].append(tables["buildings"][0])
    else:
        tables["townhall_levels"][2]["rows"][0]["PrimaryTower"] = "false"
    with pytest.raises(ValueError):
        apply_primary_availability(catalogue(), tmp_path)


def test_bh6_free_copy_is_not_charged_again_and_later_levels_are_not_waived():
    from app.village.canonical import project

    base = catalogue().definitions[0]
    d = replace(
        base,
        key="1000036",
        data_id=1000036,
        village="builder",
        section="buildings2",
        counts=tuple((h, 0 if h < 3 else 1 if h < 6 else 2) for h in range(1, 11)),
        transitions=(
            Transition(1, 3, (("builder_gold", 10),), 10, "builders"),
            Transition(2, 6, (("builder_gold", 20),), 20, "builders"),
        ),
    )
    c, revised = apply_builder_stage_unlocks(Catalogue("synthetic", (d,), (("builder", 6, True),)))
    assert revised == ("1000036",)
    assert c.definitions[0].instances[1].kind == "unlock"
    record = {
        "section": "buildings2",
        "data_id": 1000036,
        "level": 1,
        "count": 1,
        "timer": None,
        "details_json": "{}",
    }
    p = project(c, "builder", 6, (record,), frozenset({"buildings2"}), observation_consistent=True)
    # One observed copy can be the automatic one; the missing paid copy must
    # still be purchased. Both copies' level-two upgrades remain payable.
    assert p.progress.completed == 1 and p.progress.total == 4
    before = project(c, "builder", 5, (), frozenset({"buildings2"}), observation_consistent=True)
    assert before.progress.completed == 0


def test_bh6_free_wall_copies_are_bounded_and_not_all_new_walls_are_automatic():
    from app.village.canonical import project

    base = catalogue().definitions[0]
    d = replace(
        base,
        key="1000033",
        data_id=1000033,
        village="builder",
        section="buildings2",
        counts=tuple((h, 100 if h < 6 else 120) for h in range(1, 11)),
        transitions=(Transition(1, 1, (("builder_gold", 10),), 0, None),),
    )
    c, _ = apply_builder_stage_unlocks(Catalogue("synthetic", (d,), ()))
    acquisitions = c.definitions[0].instances
    assert len(acquisitions) == 120
    assert sum(t.kind == "unlock" for t in acquisitions) == 10
    assert sum(dict(t.resources or ()).get("builder_gold", 0) for t in acquisitions) == 1100
    p = project(c, "builder", 6, (), frozenset({"buildings2"}), observation_consistent=True)
    assert any("автоматически" in issue for issue in p.issues)
    assert not p.known_keys and not p.completed
    assert p.progress.exact_percent is None
    with pytest.raises(ValueError, match="availability"):
        apply_builder_stage_unlocks(
            Catalogue("synthetic", (replace(d, counts=tuple((h, 100) for h in range(1, 11))),), ())
        )


def test_primary_gate_resolution_updates_dependent_unlock_not_just_building(monkeypatch, tmp_path):
    from app.village.canonical import Requirement

    value = entity()
    value["rows"][1]["TownHallLevel"] = "3"
    d = replace(
        catalogue().definitions[0],
        counts=((1, 1), (2, 1), (3, 1)),
        issues=("Keep unrelated review", "Первичный источник: требуется сверка условий уровня 2."),
    )
    unit = replace(
        d,
        key="4000000",
        data_id=4000000,
        section="units",
        category="troop",
        counts=((1, 0), (2, 1), (3, 1)),
        issues=(),
        transitions=(Transition(1, 2, (), 0, None, requirements=(Requirement(d.key, 2),)),),
    )
    monkeypatch.setattr(
        "scripts.primary_buildings.groups",
        lambda _, name: [dict(value, name="PrimaryTower")] if name == "buildings" else [],
    )
    c, _ = apply_primary_ordinary_gates(Catalogue("synthetic", (d, unit), ()), tmp_path)
    assert c.definitions[0].transitions[1].hall == 3
    assert c.definitions[0].issues == ("Keep unrelated review",)
    assert c.definitions[1].transitions[0].hall == 3
    assert dict(c.definitions[1].counts) == {1: 0, 2: 0, 3: 1}


def test_blank_primary_gate_is_not_a_zero_gate_or_approval(monkeypatch, tmp_path):
    value = dict(entity(), name="PrimaryTower")
    value["rows"][1]["TownHallLevel"] = ""
    d = replace(
        catalogue().definitions[0],
        issues=("Первичный источник: требуется сверка условий уровня 2.",),
    )
    monkeypatch.setattr(
        "scripts.primary_buildings.groups", lambda _, name: [value] if name == "buildings" else []
    )
    c, _ = apply_primary_ordinary_gates(Catalogue("synthetic", (d,), ()), tmp_path)
    assert c.definitions[0].transitions[1].hall == 2 and c.definitions[0].issues == d.issues


def test_bob_objectives_do_not_inherit_unused_generic_csv_purchase_prices(monkeypatch, tmp_path):
    value = entity()
    value["id"] = "1000065"
    value["rows"] += [dict(value["rows"][1], BuildingLevel=str(level)) for level in (3, 4, 5)]
    for level, row in enumerate(value["rows"], 1):
        row.update(
            VillageType="1",
            BuildResource="Gold2",
            TownHallLevel="9" if level == 1 else "",
            BuildCost="100000" if level == 1 else "500000",
            UpgradeTasksRequired=str(level - 1),
        )
    base = catalogue().definitions[0]
    d = replace(
        base,
        key="1000065",
        data_id=1000065,
        village="builder",
        section="buildings2",
        counts=((9, 1),),
        transitions=(Transition(1, 9, (("builder_gold", 100000),), 0, None),)
        + tuple(Transition(level, 9, (("builder_gold", 0),), 0, None) for level in (2, 3, 4, 5)),
    )
    result, _ = apply(monkeypatch, tmp_path, value, Catalogue("synthetic", (d,), ()))
    objective = result.definitions[0].transitions[1]
    assert objective.resources == (("builder_gold", 0),) and objective.seconds == 0
    assert objective.kind == "objective"
    assert result.definitions[0].mechanic == "bob"
    from app.village.special_conditions import condition_issues

    assert condition_issues(result.definitions[0], (), None, True)
    value["rows"][1]["UpgradeTasksRequired"] = "2"
    with pytest.raises(ValueError, match="objective"):
        apply(monkeypatch, tmp_path, value, Catalogue("synthetic", (d,), ()))


def test_bob_home_slot_does_not_replace_cross_village_unlock_with_csv_th1(monkeypatch, tmp_path):
    value = entity()
    value["id"] = "1000064"
    value["rows"] = [dict(value["rows"][0], TownHallLevel="1", BuildCost="0", BuildTimeS="0")]
    d = replace(
        catalogue().definitions[0],
        key="1000064",
        data_id=1000064,
        transitions=(Transition(1, 10, (), 0, None, kind="unlock"),),
        counts=tuple((h, int(h >= 10)) for h in range(1, 19)),
    )
    result, _ = apply(monkeypatch, tmp_path, value, Catalogue("synthetic", (d,), ()))
    hut = result.definitions[0]
    assert hut.mechanic == "bob_hut" and hut.transitions[0].hall == 10
    assert not hut.issues and hut.transitions[0].resources == (("gold", 0),)
    value["rows"][0]["BuildCost"] = "100"
    with pytest.raises(ValueError, match="entitlement"):
        apply(monkeypatch, tmp_path, value, Catalogue("synthetic", (d,), ()))


def apply(monkeypatch, tmp_path, value, draft=None):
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
    monkeypatch.setattr("scripts.primary_buildings.groups", lambda *_: [value])
    return apply_primary_buildings(draft or catalogue(), tmp_path)


def test_explicit_target_price_and_seconds_replace_old_source(monkeypatch, tmp_path):
    result, decisions = apply(monkeypatch, tmp_path, entity())
    assert decisions == ("1000008",)
    assert [t.resources for t in result.definitions[0].transitions] == [
        (("gold", 100),),
        (("gold", 200),),
    ]
    assert [t.seconds for t in result.definitions[0].transitions] == [1, 2]
    assert result.coverage == catalogue().coverage
    assert result.effective_from is None
    assert result.definitions[0].provenance[0] == "synthetic-old-source"


@pytest.mark.parametrize("field", ["BuildCost", "BuildTimeD", "BuildTimeS"])
def test_blank_operation_does_not_inherit_or_fall_back(monkeypatch, tmp_path, field):
    value = entity()
    value["rows"][1][field] = ""
    result, _ = apply(monkeypatch, tmp_path, value)
    transition = result.definitions[0].transitions[1]
    assert (transition.resources if field == "BuildCost" else transition.seconds) is None


def test_zero_is_explicit_and_instant_has_no_worker_queue(monkeypatch, tmp_path):
    value = entity()
    value["rows"][0].update(BuildCost="0", BuildTimeS="0")
    result, _ = apply(monkeypatch, tmp_path, value)
    row = result.definitions[0].transitions[0]
    assert row.resources == (("gold", 0),) and row.seconds == 0 and row.queue is None


def test_hall_difference_is_visible_without_silently_rewriting_graph(monkeypatch, tmp_path):
    value = entity()
    value["rows"][1]["TownHallLevel"] = "3"
    result, _ = apply(monkeypatch, tmp_path, value)
    assert result.definitions[0].transitions[1].hall == 2
    assert result.definitions[0].issues


@pytest.mark.parametrize("reverse", [False, True])
def test_builder_hall_uses_explicit_previous_hall_column_not_blank_home_gate(
    monkeypatch, tmp_path, reverse
):
    value = entity()
    value["id"] = "1000034"
    for row in value["rows"]:
        row.update(
            VillageType="1",
            BuildResource="Gold2",
            TownHallLevel="",
            CapitalHallLevel=str(int(row["BuildingLevel"]) - 1),
        )
    if reverse:
        value["rows"].reverse()
    original = catalogue()
    d = replace(
        original.definitions[0],
        key="1000034",
        data_id=1000034,
        village="builder",
        section="buildings2",
        transitions=tuple(
            replace(t, resources=(("builder_gold", 99),))
            for t in original.definitions[0].transitions
        ),
    )
    draft = replace(original, definitions=(d,), coverage=(("builder", 1, False),))
    result, _ = apply(monkeypatch, tmp_path, value, draft)
    assert result.definitions[0].issues == ()
    assert result.definitions[0].transitions[1].resources == (("builder_gold", 200),)
    value["rows"][0]["CapitalHallLevel"] = ""
    unproven, _ = apply(monkeypatch, tmp_path, value, draft)
    assert unproven.definitions[0].issues


def test_changed_operation_changes_content_identity(monkeypatch, tmp_path):
    value = entity()
    first, _ = apply(monkeypatch, tmp_path, value)
    value["rows"][1]["BuildCost"] = "201"
    second, _ = apply(monkeypatch, tmp_path, value)
    assert first.version != second.version


def test_builder_currency_is_not_home_currency():
    value = entity()
    value["rows"][0]["VillageType"] = "1"
    value["rows"][0]["BuildResource"] = "Gold2"
    assert building_operations(value)[1]["resources"] == (("builder_gold", 100),)


@pytest.mark.parametrize("value", ["-1", "1.0", "١", "false", "9223372036854775808", None])
def test_invalid_source_integer_is_unknown(value):
    assert natural_cell(value) is None


def test_duplicate_targets_fail():
    value = entity()
    value["rows"][1]["BuildingLevel"] = "1"
    with pytest.raises(ValueError, match="Ambiguous"):
        building_operations(value)


def test_wrong_side_cannot_replace_existing_definition(monkeypatch, tmp_path):
    value = entity()
    value["rows"][0]["VillageType"] = "1"
    with pytest.raises(ValueError, match="does not match"):
        apply(monkeypatch, tmp_path, value)


def test_ordinal_acquisition_is_preserved(monkeypatch, tmp_path):
    draft = catalogue()
    old = draft.definitions[0]
    ordinal = Transition(1, 1, (("gems", 500),), 0, None)
    draft = replace(draft, definitions=(replace(old, instances=(ordinal,)),))
    result, _ = apply(monkeypatch, tmp_path, entity(), draft)
    assert result.definitions[0].instances == (ordinal,)


def weapon_setup(monkeypatch, tmp_path):
    old = catalogue().definitions[0]
    hall = replace(
        old,
        key="1000001",
        data_id=1000001,
        counts=((1, 1), (2, 1)),
        transitions=(
            Transition(1, 1, (("gold", 0),), 0, None),
            Transition(2, 2, (("gold", 100),), 1, "builders"),
        ),
    )
    weapon = replace(
        old,
        key="1000001:weapon:2",
        data_id=1000001,
        branch="weapon",
        phase_hall=2,
        counts=((1, 0), (2, 1)),
        transitions=(
            Transition(1, 2, (("gold", 0),), 0, None),
            Transition(2, 2, (("gold", 1000),), 100, "builders"),
        ),
    )
    draft = Catalogue("synthetic", (hall, weapon), (("home", 2, False),))
    tables = {
        "buildings": [
            {
                "id": "1000001",
                "rows": [
                    {"BuildingLevel": "1", "Weapon": ""},
                    {"BuildingLevel": "2", "Weapon": "SyntheticWeapon"},
                ],
            }
        ],
        "weapons": [
            {
                "name": "SyntheticWeapon",
                "rows": [
                    {
                        "Level": "1",
                        "BuildCost": "0",
                        "BuildResource": "Gold",
                        "BuildTimeD": "0",
                        "BuildTimeH": "0",
                        "BuildTimeM": "0",
                        "BuildTimeS": "0",
                    }
                ],
            }
        ],
    }
    monkeypatch.setattr("scripts.primary_buildings.groups", lambda _, name: tables[name])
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
    return draft, tables


def test_primary_weapon_removes_obsolete_paid_levels(monkeypatch, tmp_path):
    draft, _ = weapon_setup(monkeypatch, tmp_path)
    result, revised = apply_primary_weapons(draft, tmp_path)
    assert revised == ("1000001:weapon:2",)
    weapon = result.definitions[1]
    assert len(weapon.transitions) == 1
    assert weapon.transitions[0].kind == "unlock"
    assert weapon.transitions[0].requirements[0].definition == "1000001"
    assert result.definitions[0] == draft.definitions[0]
    assert result.coverage == draft.coverage


def test_weapon_binding_uses_explicit_reference_not_fuzzy_name(monkeypatch, tmp_path):
    draft, tables = weapon_setup(monkeypatch, tmp_path)
    tables["weapons"][0]["name"] = "SyntheticWeaponSimilar"
    with pytest.raises(ValueError, match="no explicit"):
        apply_primary_weapons(draft, tmp_path)


def test_blank_hall_weapon_does_not_inherit_previous_phase(monkeypatch, tmp_path):
    draft, tables = weapon_setup(monkeypatch, tmp_path)
    tables["buildings"][0]["rows"][1]["Weapon"] = ""
    with pytest.raises(ValueError, match="no explicit"):
        apply_primary_weapons(draft, tmp_path)


def test_weapon_missing_price_is_unknown_not_free(monkeypatch, tmp_path):
    draft, tables = weapon_setup(monkeypatch, tmp_path)
    tables["weapons"][0]["rows"][0]["BuildCost"] = ""
    result, _ = apply_primary_weapons(draft, tmp_path)
    assert result.definitions[1].transitions[0].resources is None


def test_extremely_long_integer_cannot_escape_source_validation():
    assert natural_cell("9" * 5000) is None


def test_boto_has_real_price_but_does_not_invent_worker_entitlement(monkeypatch, tmp_path):
    value = entity()
    value["id"] = "1000047"
    value["rows"] = [value["rows"][0]]
    value["rows"][0].update(
        VillageType="1",
        BuildResource="Diamonds",
        BuildCost="1000",
        BuildTimeS="0",
        TownHallLevel="2",
    )
    result, revised = apply(monkeypatch, tmp_path, value)
    boto = result.definitions[-1]
    assert revised == ("1000047",)
    assert boto.data_id == 1000047 and boto.village == "builder"
    assert boto.transitions[0].resources == (("gems", 1000),)
    assert boto.transitions[0].seconds == 0 and boto.transitions[0].queue is None
    assert boto.mechanic == "boto" and dict(boto.counts)[1] == 0 and dict(boto.counts)[2] == 1
    from app.village.special_conditions import condition_issues

    assert condition_issues(boto, (), None, True)


def test_trap_schema_has_minutes_not_fabricated_missing_seconds(monkeypatch, tmp_path):
    value = entity()
    value["id"] = "12000000"
    for row in value["rows"]:
        row["Level"] = row.pop("BuildingLevel")
        row.pop("BuildTimeS")
        row["BuildTimeM"] = "1"
    monkeypatch.setattr("scripts.primary_buildings.groups", lambda *_: [value])
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    "traps": {
                        "url": "https://game-assets.clashofclans.com/"
                        + "a" * 40
                        + "/logic/traps.csv",
                        "csv_sha256": "b" * 64,
                    }
                }
            }
        )
    )
    old = catalogue().definitions[0]
    draft = replace(
        catalogue(),
        definitions=(
            replace(old, key="12000000", data_id=12000000, category="trap", section="traps"),
        ),
    )
    result, revised = apply_primary_traps(draft, tmp_path)
    assert revised == ("12000000",)
    assert result.definitions[0].transitions[0].seconds == 60
    assert result.definitions[0].transitions[1].resources == (("gold", 200),)


def test_own_hall_source_precondition_is_previous_not_target_hall(monkeypatch, tmp_path):
    value = entity()
    value["id"] = "1000001"
    value["rows"][0]["TownHallLevel"] = "0"
    value["rows"][1]["TownHallLevel"] = "1"
    old = catalogue().definitions[0]
    draft = replace(catalogue(), definitions=(replace(old, key="1000001", data_id=1000001),))
    result, _ = apply(monkeypatch, tmp_path, value, draft)
    assert result.definitions[0].issues == ()
    assert [t.hall for t in result.definitions[0].transitions] == [1, 2]


@pytest.mark.parametrize(
    "side,primary,alternative,expected",
    [
        ("", "Gold", "Elixir", ("elixir", "gold")),
        ("1", "Gold2", "Elixir2", ("builder_elixir", "builder_gold")),
    ],
)
def test_wall_alternative_is_not_double_counted_or_inherited(side, primary, alternative, expected):
    value = entity()
    value["rows"][0].update(VillageType=side, BuildResource=primary, AltBuildResource="")
    value["rows"][1]["AltBuildResource"] = alternative
    operations = building_operations(value)
    assert operations[1]["resources"] == ((expected[1], 100),)
    assert operations[1]["alternatives"] == ()
    assert operations[2]["resources"] == ()
    assert operations[2]["alternatives"] == tuple((currency, 200) for currency in expected)


def test_home_alternative_is_never_a_builder_currency_fallback():
    value = entity()
    value["rows"][1]["AltBuildResource"] = "Elixir2"
    operation = building_operations(value)[2]
    assert operation["resources"] is None and operation["alternatives"] == ()


def worker_setup(monkeypatch, tmp_path):
    rows = [
        {"name": name, "rows": [{"NumberValue": str(price)}]}
        for name, price in (
            ("WORKER_COST_2ND", 0),
            ("WORKER_COST_3RD", 500),
            ("WORKER_COST_4TH", 1000),
            ("WORKER_COST_5TH", 2000),
        )
    ]
    monkeypatch.setattr("scripts.primary_buildings.groups", lambda *_: rows)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "files": {
                    "globals": {
                        "url": "https://game-assets.clashofclans.com/"
                        + "a" * 40
                        + "/logic/globals.csv",
                        "csv_sha256": "b" * 64,
                    }
                }
            }
        )
    )
    old = catalogue().definitions[0]
    hut = replace(
        old,
        key="1000015",
        data_id=1000015,
        counts=((1, 5), (2, 5)),
        transitions=(
            Transition(1, 1, (("gems", 0),), 0, None),
            Transition(2, 2, (("gold", 100),), 10, "builders"),
        ),
    )
    return replace(catalogue(), definitions=(hut,)), rows


def test_huts_have_ordinal_gems_not_five_generic_free_acquisitions(monkeypatch, tmp_path):
    draft, _ = worker_setup(monkeypatch, tmp_path)
    result, changed = apply_primary_worker_acquisitions(draft, tmp_path)
    assert changed == ("1000015",)
    hut = result.definitions[0]
    assert [t.resources for t in hut.instances] == [
        (("gems", price),) for price in (0, 0, 500, 1000, 2000)
    ]
    assert hut.transitions == draft.definitions[0].transitions
    assert all(t.seconds == 0 and t.queue is None for t in hut.instances)
    assert result.coverage == draft.coverage


def test_missing_ordinal_price_is_not_assumed_zero(monkeypatch, tmp_path):
    draft, rows = worker_setup(monkeypatch, tmp_path)
    rows.pop()
    result, _ = apply_primary_worker_acquisitions(draft, tmp_path)
    assert result.definitions[0].instances[4].resources is None


def test_duplicate_global_worker_price_fails(monkeypatch, tmp_path):
    draft, rows = worker_setup(monkeypatch, tmp_path)
    rows.append(rows[0])
    with pytest.raises(ValueError, match="Ambiguous"):
        apply_primary_worker_acquisitions(draft, tmp_path)
