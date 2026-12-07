"""Synthetic observation oracles, not source approval or private game exports."""

import json
from dataclasses import replace

import pytest

from app.village.canonical import Catalogue, Definition, Requirement, Transition, project
from app.village.catalogue import decode, encode
from app.village.special_conditions import ExportContext, condition_issues


def row(identifier, level=1, *, section="buildings", count=1, timer=None, **details):
    return {
        "section": section,
        "data_id": identifier,
        "level": level,
        "count": count,
        "timer": timer,
        "details_json": json.dumps(details),
    }


def definition(mechanic):
    if mechanic == "gear_up":
        return Definition(
            "1000008:gear",
            1000008,
            "home",
            "buildings",
            "gear_up",
            "Synthetic",
            "gear_up",
            ((9, 1),),
            (
                Transition(
                    1,
                    9,
                    (("gold", 100),),
                    10,
                    "master_builder",
                    (Requirement("1000008", 7),),
                    kind="gear_up",
                    locks=("master_builder",),
                ),
            ),
            ("synthetic",),
            mechanic=mechanic,
        )
    return Definition(
        "1000047" if mechanic == "boto" else "1000065",
        1000047 if mechanic == "boto" else 1000065,
        "builder",
        "buildings2",
        "other",
        "Synthetic",
        "level",
        ((9, 1),),
        (Transition(1, 9, (("gems", 1000),), 0, None, kind="construction"),)
        + (
            ()
            if mechanic == "boto"
            else tuple(
                Transition(i, 9, (("builder_gold", 0),), 0, None, kind="objective")
                for i in range(2, 6)
            )
        ),
        ("synthetic",),
        mechanic=mechanic,
    )


def context(rows, sections=None, consistent=True):
    return ExportContext(
        tuple(rows), frozenset(sections or {r["section"] for r in rows}), consistent
    )


@pytest.mark.parametrize("mechanic,level", [("boto", 1), ("bob", 5)])
def test_completed_special_objects_do_not_require_reconstructing_old_task_order(mechanic, level):
    d = definition(mechanic)
    records = (row(d.data_id, level, section="buildings2"),)
    assert condition_issues(d, records, None, True) == ()
    assert condition_issues(d, records, None, False)


@pytest.mark.parametrize("mechanic,level", [("boto", 2), ("bob", 6)])
def test_unsupported_special_level_is_not_completion_proof(mechanic, level):
    d = definition(mechanic)
    assert condition_issues(d, (row(d.data_id, level, section="buildings2"),), None, True)


def test_external_condition_does_not_borrow_a_different_local_snapshot():
    d = definition("gear_up")
    rows = [row(1000008, 7), row(1000041, 4, section="buildings2")]
    assert condition_issues(
        d, (row(1000008, 6),), context(rows, {"buildings", "buildings2", "heroes2"}), True
    )


@pytest.mark.parametrize("fault", ["count", "level", "timer", "section", "details"])
def test_special_export_context_requires_bounded_literal_records(fault):
    r = row(1000008, 7)
    if fault == "count":
        r["count"] = True
    elif fault in {"level", "timer"}:
        r[fault] = -1
    elif fault == "section":
        r["section"] = "not-in-declared-sections"
    else:
        r["details_json"] = "[]"
    with pytest.raises(ValueError):
        context([r], {"buildings"})


def test_home_bob_hut_entitlement_is_cross_village_not_a_generic_th1_purchase():
    d = replace(
        definition("boto"),
        key="1000064",
        data_id=1000064,
        village="home",
        section="buildings",
        mechanic="bob_hut",
        counts=((9, 0), (10, 1)),
        transitions=(Transition(1, 10, (), 0, None, kind="unlock"),),
    )
    c = Catalogue("synthetic", (d,), (("home", 10, True),))
    c.validate()
    assert not condition_issues(d, (row(1000064, 1),), None, True)
    assert not condition_issues(d, (), context([row(1000065, 5, section="buildings2")]), True)
    assert condition_issues(d, (), context([row(1000065, 4, section="buildings2")]), True)
    assert condition_issues(d, (), context([row(1000065, 99, section="buildings2")]), True)


def test_completed_gear_is_not_invalidated_by_ordinary_parent_upgrade_timer():
    d = definition("gear_up")
    assert not condition_issues(d, (row(1000008, 7, gear_up=1, timer=30),), None, True)


@pytest.mark.parametrize("value", [True, "1", 2, -1, None])
def test_gear_completion_requires_literal_supported_counter(value):
    assert condition_issues(definition("gear_up"), (row(1000008, 7, gear_up=value),), None, True)


@pytest.mark.parametrize("count", [2, 3])
def test_gear_completion_does_not_accept_multiple_completed_slots(count):
    assert condition_issues(
        definition("gear_up"), (row(1000008, 7, count=count, gear_up=1),), None, True
    )


def test_boto_uses_five_observed_huts_not_manual_number_of_builders():
    d = definition("boto")
    assert not condition_issues(d, (), context([row(1000015, 1, count=5)]), True)
    assert condition_issues(d, (), context([row(1000015, 1, count=4)]), True)
    assert condition_issues(d, (), context([row(1000015, 0, count=5)]), True)
    assert condition_issues(d, (), context([row(1000015, 1, count=5)], consistent=False), True)


def test_future_gear_requires_completed_counterpart_not_its_target_timer():
    d = definition("gear_up")
    base = [row(1000008, 7), row(1000041, 3, section="buildings2", timer=5)]
    sections = {"buildings", "buildings2", "heroes2"}
    assert condition_issues(d, tuple(base[:1]), context(base, sections), True)
    base[1] = row(1000041, 4, section="buildings2")
    assert not condition_issues(d, tuple(base[:1]), context(base, sections), True)


@pytest.mark.parametrize(
    "section,identifier", [("buildings2", 1000041), ("heroes2", 28000003), ("buildings", 1000009)]
)
@pytest.mark.parametrize("metadata", [{"timer": 1}, {"active_status_unknown": True}])
def test_other_village_activity_cannot_be_assumed_not_to_use_master_builder(
    section, identifier, metadata
):
    d = definition("gear_up")
    rows = [row(1000008, 7), row(1000041, 4, section="buildings2")]
    rows.append(row(identifier, 4, section=section, **metadata))
    assert condition_issues(
        d, tuple(rows[:1]), context(rows, {"buildings", "buildings2", "heroes2"}), True
    )


def bob_evidence():
    return [row(i, 10, gear_up=1) for i in (1000008, 1000009, 1000013)] + [
        row(4000031, 18, section="units2"),
        row(1000044, 9, section="buildings2"),
        row(28000003, 20, section="heroes2"),
        row(28000005, 25, section="heroes2"),
    ]


def test_bob_all_four_objectives_are_order_independent_and_not_automatically_completed():
    d = definition("bob")
    assert not condition_issues(d, (), context(bob_evidence()), True)
    assert not condition_issues(d, (), context(list(reversed(bob_evidence()))), True)
    p = project(
        Catalogue("synthetic", (d,), (("builder", 9, True),)),
        "builder",
        9,
        (row(1000065, 1, section="buildings2"),),
        frozenset({"buildings2"}),
        observation_consistent=True,
        context=context(bob_evidence() + [row(1000065, 1, section="buildings2")]),
    )
    assert p.progress.completed == 1 and p.progress.total == 5
    assert not p.progress.full_selected_scope and not p.issues


@pytest.mark.parametrize("index", range(7))
def test_bob_incomplete_objectives_do_not_turn_remaining_levels_into_unconditional_free_taps(index):
    rows = bob_evidence()
    rows[index] = dict(rows[index], level=0, details_json="{}")
    assert condition_issues(definition("bob"), (), context(rows), True)


@pytest.mark.parametrize("identifier", [1000034, 1000038, 1000046, 1000058, 1000082])
def test_builder_hall_resource_or_army_levels_do_not_satisfy_defense_task(identifier):
    rows = bob_evidence()
    rows[4] = row(identifier, 9, section="buildings2")
    assert condition_issues(definition("bob"), (), context(rows), True)


def test_v4_mechanics_roundtrip_and_old_v3_does_not_invent_conditions():
    c = Catalogue("synthetic", (definition("boto"),), ())
    assert decode(encode(c)) == c
    data = json.loads(encode(replace(c, definitions=(replace(c.definitions[0], mechanic=None),))))
    data["schema"] = "canonical-village-v3"
    data["catalogue"]["definitions"][0].pop("mechanic")
    data["catalogue"]["definitions"][0].pop("consumes")
    assert decode(json.dumps(data).encode()).definitions[0].mechanic is None
    data["catalogue"]["definitions"][0]["mechanic"] = None
    with pytest.raises(ValueError, match="v4"):
        decode(json.dumps(data).encode())


@pytest.mark.parametrize(
    "fault", [{"data_id": 1}, {"village": "home"}, {"branch": "weapon"}, {"mechanic": "unknown"}]
)
def test_reviewed_mechanic_cannot_be_applied_to_an_unrelated_entity(fault):
    with pytest.raises(ValueError):
        Catalogue("synthetic", (replace(definition("boto"), **fault),), ()).validate()
