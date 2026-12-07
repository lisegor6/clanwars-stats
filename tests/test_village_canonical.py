"""Hand-calculated adapter oracles. Synthetic prices are not source approval."""

import json
from dataclasses import replace

import pytest

from app.village.canonical import Catalogue, Definition, Requirement, Transition, project


def tower(**changes):
    return replace(
        Definition(
            "tower",
            1000008,
            "home",
            "buildings",
            "defenses",
            "Tower",
            "level",
            ((1, 2), (2, 3)),
            (
                Transition(1, 1, (("gold", 10),), 10, "builders"),
                Transition(2, 2, (("gold", 20),), 20, "builders"),
            ),
            ("synthetic-test-oracle",),
        ),
        **changes,
    )


def record(level, count=1, timer=None, **changes):
    return dict(
        section="buildings",
        data_id=1000008,
        level=level,
        timer=timer,
        count=count,
        details_json=changes.pop("details_json", "{}"),
        **changes,
    )


def calculate(records, **changes):
    catalogue = changes.pop(
        "catalogue", Catalogue("synthetic-v1", (tower(),), (("home", 2, True),))
    )
    return project(
        catalogue,
        "home",
        2,
        tuple(records),
        frozenset({"buildings"}),
        observation_consistent=changes.pop("consistent", True),
        **changes,
    )


def test_heterogeneous_copies_active_and_unbuilt_use_real_adapter():
    result = calculate([record(2), record(1, timer=7)])
    # Three available copies, two milestones each; completed 2+1+0=3 of 6.
    assert (result.progress.completed, result.progress.total) == (3, 6)
    assert str(result.progress.exact_percent) == "50"
    assert result.completed == (("tower:1", 2), ("tower:2", 1))
    assert [(o.current, o.maximum, o.copies) for o in result.objects] == [
        (0, 2, 1),
        (1, 2, 1),
        (2, 2, 1),
    ]
    assert result.progress.full_selected_scope is False
    category, per_category = result.categories[0]
    assert category == "defenses"
    assert per_category.completed == 3 and per_category.total == 6


def test_reordering_does_not_change_counters_or_schedule():
    a = [record(1), record(2), record(1, timer=9)]
    assert calculate(a) == calculate(list(reversed(a)))


def supercharge_catalogue():
    parent = tower(counts=((2, 2),))
    branch = tower(
        key="tower:sc",
        branch="supercharge",
        counts=((2, 2),),
        transitions=(
            Transition(
                1, 2, (("gold", 5),), 5, "builders", (Requirement("tower", 2),), kind="supercharge"
            ),
            Transition(
                2, 2, (("gold", 7),), 7, "builders", (Requirement("tower", 2),), kind="supercharge"
            ),
        ),
    )
    return Catalogue("synthetic", (parent, branch), (("home", 2, True),))


def test_supercharge_cannot_borrow_a_different_copys_maximum_parent():
    c = supercharge_catalogue()
    result = calculate(
        [record(1, details_json='{"supercharge":0}'), record(2, details_json='{"supercharge":2}')],
        catalogue=c,
    )
    pending = next(s for s in result.work if s.id == "tower:sc:i0:1")
    assert pending.dependencies == frozenset({"tower:i0:2"})
    assert result == calculate(
        [record(2, details_json='{"supercharge":2}'), record(1, details_json='{"supercharge":0}')],
        catalogue=c,
    )


def test_contradictory_completed_supercharge_on_low_parent_is_not_history_evidence():
    result = calculate(
        [record(1, details_json='{"supercharge":1}'), record(2, details_json='{"supercharge":0}')],
        catalogue=supercharge_catalogue(),
    )
    assert result.progress.exact_percent is None
    assert "tower:sc:1" not in result.known_keys
    assert any("противоречат" in issue for issue in result.issues)


def test_anonymous_equal_level_supercharge_copies_use_distinct_parents_and_keep_one_binding():
    result = calculate(
        [record(1, 2, details_json='{"supercharge":0}')], catalogue=supercharge_catalogue()
    )
    pending = {s.id: s.dependencies for s in result.work if s.id.startswith("tower:sc")}
    assert pending["tower:sc:i0:1"] == frozenset({"tower:i0:2"})
    assert pending["tower:sc:i1:1"] == frozenset({"tower:i1:2"})
    assert pending["tower:sc:i0:2"] == frozenset({"tower:sc:i0:1", "tower:i0:2"})
    assert pending["tower:sc:i1:2"] == frozenset({"tower:sc:i1:1", "tower:i1:2"})


def test_reviewed_supercharge_prices_do_not_guess_previous_reset_entitlement():
    c = supercharge_catalogue()
    c = replace(
        c, definitions=(c.definitions[0], replace(c.definitions[1], mechanic="supercharge"))
    )
    result = calculate([record(2, 2)], catalogue=c)
    assert result.progress.exact_percent == 50
    assert c.definitions[1].transitions[0].resources == (("gold", 5),)
    full = calculate([record(2, 2, details_json='{"supercharge":2}')], catalogue=c)
    assert full.progress.full_selected_scope


def test_reviewed_supercharge_cannot_bind_a_different_facility_or_nonmaximum_parent():
    c = supercharge_catalogue()
    wrong = replace(
        c.definitions[1],
        mechanic="supercharge",
        transitions=tuple(
            replace(t, requirements=(Requirement("tower", 1),))
            for t in c.definitions[1].transitions
        ),
    )
    with pytest.raises(ValueError, match="globally maximum"):
        replace(c, definitions=(c.definitions[0], wrong)).validate()


def test_higher_hall_review_issue_does_not_poison_lower_hall_history_or_full():
    d = tower(hall_issues=((2, "merge lineage not reviewed"),))
    c = Catalogue("synthetic-scoped", (d,), (("home", 1, True), ("home", 2, True)))
    low = project(
        c, "home", 1, (record(1, 2),), frozenset({"buildings"}), observation_consistent=True
    )
    assert not low.issues and low.progress.full_selected_scope
    # Future milestones remain known zero counters across a later promotion.
    assert low.known_keys == ("tower:1", "tower:2")
    high = calculate([record(2, 3)], catalogue=c)
    assert any("merge lineage" in issue for issue in high.issues)
    assert high.progress.exact_percent is None
    assert not high.known_keys


def test_nonupgradeable_seasonal_helper_is_visible_without_invented_steps_or_gem_prices():
    helper = tower(
        key="seasonal-helper",
        data_id=93000003,
        section="helpers",
        category="helpers",
        counts=(),
        transitions=(),
        classification="seasonal_non_upgradeable",
    )
    c = Catalogue("synthetic", (tower(), helper), (("home", 2, True),))
    raw = dict(record(1), section="helpers", data_id=93000003)
    p = project(
        c,
        "home",
        2,
        (record(2, 3), raw),
        frozenset({"helpers", "buildings"}),
        observation_consistent=True,
    )
    assert p.progress.full_selected_scope
    assert p.progress.total == 6 and p.progress.completed == 6
    assert not any(o.definition == "seasonal-helper" for o in p.objects)


def test_seasonal_nonupgradeable_classification_cannot_hide_paid_levels():
    with pytest.raises(ValueError, match="Non-upgradeable"):
        Catalogue("synthetic", (tower(classification="seasonal_non_upgradeable"),), ()).validate()


def test_seasonal_upgrades_are_visible_but_do_not_change_permanent_full_or_history():
    special = tower(
        key="seasonal",
        data_id=1000097,
        counts=((2, 1),),
        classification="seasonal_upgradeable",
        category="crafted",
    )
    c = Catalogue("synthetic", (tower(), special), (("home", 2, True),))
    result = calculate([record(2, 3), dict(record(1), data_id=1000097)], catalogue=c)
    assert result.progress.full_selected_scope
    assert result.progress.completed == result.progress.total == 6
    assert result.completed == (("tower:1", 3), ("tower:2", 3))
    assert all(not key.startswith("seasonal:") for key in result.known_keys)
    assert result.seasonal is not None
    assert result.seasonal.progress.completed == 1 and result.seasonal.progress.total == 2
    assert any(o.definition == "seasonal" for o in result.objects)


def test_unknown_seasonal_price_does_not_hide_known_permanent_progress():
    special = tower(
        key="seasonal",
        data_id=1000097,
        counts=((2, 1),),
        classification="seasonal_upgradeable",
        issues=("Unconfirmed season bounds",),
    )
    c = Catalogue("synthetic", (tower(), special), (("home", 2, True),))
    result = calculate([record(2, 3)], catalogue=c)
    assert result.issues == () and result.progress.full_selected_scope
    assert result.seasonal is not None and result.seasonal.issues
    # A complete export with no observed seasonal job does not invent occupancy.


def test_active_seasonal_builder_is_not_assumed_free_in_permanent_forecast():
    special = tower(
        key="seasonal",
        data_id=1000097,
        counts=((2, 1),),
        classification="seasonal_upgradeable",
    )
    c = Catalogue("synthetic", (tower(), special), (("home", 2, True),))
    result = calculate([record(1, 3), dict(record(1, timer=99), data_id=1000097)], catalogue=c)
    assert result.seasonal is not None


@pytest.mark.parametrize(
    "types",
    [
        None,
        True,
        "x",
        [None],
        [{"modules": 0}],
        [{"modules": [None]}],
        [{"modules": [{"data": True}]}],
        [{"modules": [{"data": 102000033, "lvl": "2"}]}],
        [{"modules": [{"data": 102000033, "lvl": 2, "timer": -1}]}],
    ],
)
def test_malformed_nested_module_metadata_is_uncertainty_not_a_read_path_crash(types):
    parent = dict(record(1), data_id=1000097, details_json=json.dumps({"types": types}))
    result = calculate([record(2, 3), parent])
    assert result.issues and result.progress.exact_percent is None
    assert not result.progress.full_selected_scope


def test_first_unlock_can_skip_automatic_levels_without_inventing_upgrades():
    d = tower(
        transitions=(
            Transition(15, 1, (), 0, None, kind="unlock"),
            Transition(16, 2, (("gold", 20),), 20, "builders"),
        )
    )
    result = calculate([record(15, 3)], catalogue=Catalogue("v", (d,), (("home", 2, True),)))
    assert (result.progress.completed, result.progress.total) == (3, 6)
    assert result.completed == (("tower:15", 3),)


def test_full_requires_every_available_copy_and_literal_scope_acceptance():
    assert calculate([record(2, 3)]).progress.full_selected_scope
    assert not calculate([record(2, 2)]).progress.full_selected_scope
    assert not calculate([record(2, 3)], consistent=False).progress.full_selected_scope
    catalogue = Catalogue("v", (tower(),), (("home", 2, False),))
    result = calculate([record(2, 3)], catalogue=catalogue)
    assert result.progress.known_percent == 100
    assert result.progress.exact_percent is None


def test_partial_prices_do_not_make_quantified_progress_unknown():
    d = tower(
        transitions=(
            Transition(1, 1, None, 10, "builders"),
            Transition(2, 2, None, None, "builders"),
        )
    )
    result = calculate([record(1, 3)], catalogue=Catalogue("v", (d,), (("home", 2, True),)))
    assert result.progress.exact_percent == 50


def test_unavailable_objects_and_unknown_ids_are_not_silently_discarded():
    result = calculate([record(2, 3), dict(record(2), data_id=12345)])
    assert result.progress.exact_percent is None
    assert any("12345" in issue for issue in result.issues)
    d = tower(counts=((1, 2), (2, 0)))
    result = calculate([record(2)], catalogue=Catalogue("v", (d,), (("home", 2, True),)))
    assert result.progress.full_selected_scope is False
    assert any("scope" in issue for issue in result.issues)


def test_missing_section_does_not_turn_every_unseen_object_into_known_unbuilt():
    result = project(
        Catalogue("v", (tower(),), (("home", 2, True),)),
        "home",
        2,
        (),
        frozenset(),
        observation_consistent=True,
    )
    assert result.progress.total == 0 and result.progress.exact_percent is None
    assert result.objects[0].current is None


@pytest.mark.parametrize(
    "level,count,timer", [(3, 1, None), (None, 1, None), (2, 4, None), (2, 3, None)]
)
def test_incompatible_observed_levels_and_counts(level, count, timer):
    result = calculate([record(level, count, timer)])
    assert (result.progress.exact_percent is not None) == (level == 2 and count == 3)


def test_maxed_object_with_active_upgrade_is_not_whole_scope_complete():
    result = calculate([record(2, timer=0), record(2, 2)])
    assert result.progress.exact_percent is None
    assert any("вне текущего scope" in issue for issue in result.issues)


def test_scope_omits_next_hall_and_not_global_max():
    d = tower(
        transitions=tower().transitions + (Transition(3, 3, (("gold", 100),), 100, "builders"),)
    )
    result = calculate([record(2, 3)], catalogue=Catalogue("v", (d,), (("home", 2, True),)))
    assert result.progress.full_selected_scope
    assert all(o.maximum == 2 for o in result.objects)


def test_nested_modules_keep_identity_and_unknown_module_blocks_full():
    module = tower(
        key="module",
        data_id=102000033,
        branch="module",
        category="crafted_modules",
        counts=((2, 1),),
    )
    parent = record(2)
    parent["details_json"] = json.dumps(
        {"types": [{"data": 103000011, "modules": [{"data": 102000033, "lvl": 1}]}]}
    )
    # Synthetic parent represents one crafting-station record, separately to tower.
    parent["data_id"] = 1000097
    result = calculate(
        [record(2, 3), parent], catalogue=Catalogue("v", (tower(), module), (("home", 2, True),))
    )
    assert ("module:1", 1) in result.completed
    assert any("1000097" in issue for issue in result.issues)


@pytest.mark.parametrize("parent_id", [103000012, None, True, "103000011"])
def test_module_from_foreign_or_malformed_parent_cannot_confirm_history(parent_id):
    module = tower(
        key="module",
        data_id=102000033,
        branch="module",
        counts=((2, 1),),
        transitions=tuple(replace(t, locks=("crafted:103000011",)) for t in tower().transitions),
    )
    station = tower(
        key="station",
        data_id=1000097,
        classification="seasonal_non_upgradeable",
        counts=(),
        transitions=(),
    )
    catalogue = Catalogue("v", (module, station), (("home", 2, True),))
    parent = dict(
        record(None),
        data_id=1000097,
        details_json=json.dumps(
            {"types": [{"data": parent_id, "modules": [{"data": 102000033, "lvl": 2}]}]}
        ),
    )
    result = calculate([parent], catalogue=catalogue)
    assert result.progress.exact_percent is None
    assert "module:1" not in result.known_keys and "module:2" not in result.known_keys
    assert not result.completed
    assert any("crafted" in issue for issue in result.issues)


def test_correct_module_parent_retains_known_progress():
    module = tower(
        key="module",
        data_id=102000033,
        branch="module",
        counts=((2, 1),),
        transitions=tuple(replace(t, locks=("crafted:103000011",)) for t in tower().transitions),
    )
    station = tower(
        key="station",
        data_id=1000097,
        classification="seasonal_non_upgradeable",
        counts=(),
        transitions=(),
    )
    catalogue = Catalogue("v", (module, station), (("home", 2, True),))
    parent = dict(
        record(None),
        data_id=1000097,
        details_json=json.dumps(
            {"types": [{"data": 103000011, "modules": [{"data": 102000033, "lvl": 1}]}]}
        ),
    )
    result = calculate([parent], catalogue=catalogue)
    assert result.issues == ()
    assert str(result.progress.exact_percent) == "50"
    assert result.completed == (("module:1", 1),)


def test_prerequisites_are_in_real_instance_dag():
    facility = tower(key="lab", data_id=1000007, counts=((2, 1),))
    d = tower(
        transitions=(
            Transition(1, 1, (), 0, None),
            Transition(2, 2, (("gold", 20),), 20, "lab", (Requirement("lab", 2),)),
        )
    )
    result = calculate(
        [record(1, 3), dict(record(1), data_id=1000007)],
        catalogue=Catalogue("v", (d, facility), (("home", 2, True),)),
    )
    assert result.progress.completed == 4


@pytest.mark.parametrize(
    "change",
    [
        {"counts": ((2, True),)},
        {"counts": ((2, 1), (2, 2))},
        {"provenance": ()},
        {"branch": "guessed"},
        {"key": ""},
        {"transitions": ()},
        {"transitions": (Transition(1, 1, (("builder_gold", 1),), 0, None),)},
        {"transitions": (Transition(1, 1, (), 0, None, (Requirement("absent", 1),)),)},
        {"transitions": (Transition(2, 1, (), 0, None), Transition(1, 1, (), 0, None))},
        {"transitions": (Transition(1, 1, (), 0, None, (Requirement("tower", 1),)),)},
    ],
)
def test_invalid_catalogue_rejected_before_any_view(change):
    with pytest.raises(ValueError):
        Catalogue("v", (tower(**change),), (("home", 2, True),)).validate()


@pytest.mark.parametrize("accepted", ["false", 0, 1, None])
def test_truthiness_is_not_catalogue_evidence(accepted):
    with pytest.raises(ValueError):
        Catalogue("v", (tower(),), (("home", 2, accepted),)).validate()


def test_unknown_capacity_never_assumes_six_builders():
    result = calculate([record(1, 3)])
    assert result.progress.exact_percent == 50
