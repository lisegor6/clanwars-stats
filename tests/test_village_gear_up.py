"""Gear-up slots are not one purchase for each same-type parent building."""

import json
from dataclasses import replace

import pytest
from test_village_canonical import record, tower

from app.village.canonical import Catalogue, Requirement, Transition, project
from scripts.build_village_catalogue import compile_gear_up


def catalogue():
    parent = tower(counts=((2, 7),))
    branch = tower(
        key="tower:gear",
        branch="gear_up",
        category="gear_up",
        counts=((2, 1),),
        transitions=(
            Transition(
                1,
                2,
                (("gold", 100),),
                20,
                "master_builder",
                (Requirement("tower", 2),),
                kind="gear_up",
            ),
        ),
    )
    return Catalogue("synthetic-gear", (parent, branch), (("home", 2, True),))


def calculate(records):
    return project(
        catalogue(),
        "home",
        2,
        tuple(records),
        frozenset({"buildings"}),
        observation_consistent=True,
    )


def test_seven_parents_create_one_pending_gear_up_not_seven():
    result = calculate([record(2, count=7)])
    gear = [w for w in result.work if w.kind == "gear_up"]
    assert len(gear) == 1 and gear[0].state == "future"
    assert result.progress.total == 15 and result.progress.completed == 14


def test_one_geared_parent_completes_single_branch_without_discarding_other_copies():
    result = calculate(
        [record(2, count=6), dict(record(2), details_json=json.dumps({"gear_up": 1}))]
    )
    assert result.progress.full_selected_scope
    assert result.progress.completed == result.progress.total == 15
    assert (
        calculate([dict(record(2), details_json=json.dumps({"gear_up": 1})), record(2, count=6)])
        == result
    )


def test_parent_timer_is_not_assumed_to_be_gear_up_and_duplicates_are_conflicts():
    active = calculate([record(2, count=6), record(1, timer=5)])
    branch = next(w for w in active.work if w.kind == "gear_up")
    assert branch.state == "unknown" and branch.payment_confirmed is None
    duplicates = calculate(
        [record(2, count=5), dict(record(2, count=2), details_json='{"gear_up":1}')]
    )
    assert duplicates.issues and duplicates.progress.exact_percent is None


def test_missing_parent_section_is_not_a_proven_unowned_gear_up():
    result = project(catalogue(), "home", 2, (), frozenset(), observation_consistent=True)
    assert result.progress.exact_percent is None
    assert all(w.state == "unknown" for w in result.work if w.kind == "gear_up")


def test_catalogue_cannot_declare_seven_gear_up_slots():
    c = catalogue()
    with pytest.raises(ValueError, match="one explicit slot"):
        replace(
            c, definitions=(c.definitions[0], replace(c.definitions[1], counts=((2, 7),)))
        ).validate()


def test_source_cross_village_gate_and_dedicated_worker_never_become_home_builder():
    gear = {
        "cost": 100,
        "costResource": "Gold",
        "time": {"seconds": 20},
        "requiresLevel": 2,
        "requiresBuilderBuildingLevel": 4,
    }
    d = compile_gear_up(
        1000008, {"name": "Synthetic cannon"}, {1: 0, 2: 7}, gear, 2, 1000044, ("synthetic",)
    )
    assert d.counts == ((1, 0), (2, 1))
    assert d.transitions[0].queue == "master_builder"
    assert d.transitions[0].locks == ("master_builder",)
    assert any("1000044" in issue and "4" in issue for issue in d.issues)
