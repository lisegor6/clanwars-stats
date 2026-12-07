"""Hand-computed merge conservation, not source approval or game ID guesses."""

import json
from dataclasses import replace

import pytest

from app.village.canonical import (
    Catalogue,
    Consumption,
    Definition,
    Requirement,
    Transition,
    project,
)
from app.village.catalogue import decode, encode


def model():
    parent = Definition(
        "parent",
        1000008,
        "home",
        "buildings",
        "defenses",
        "Parent",
        "level",
        ((2, 4),),
        tuple(Transition(i, 2, (("gold", i * 10),), i, "builders") for i in range(1, 4)),
        ("synthetic-oracle",),
    )
    merge = replace(
        parent,
        key="merge",
        data_id=1000085,
        name="Merge",
        counts=((2, 2),),
        transitions=(Transition(1, 2, (("gold", 100),), 10, "builders"),),
        consumes=(Consumption(1, Requirement("parent", 2, 2)),),
    )
    return Catalogue("synthetic-consumption", (parent, merge), (("home", 2, True),))


def row(identifier, level, count=1, timer=None, **extra):
    return dict(
        section="buildings",
        data_id=identifier,
        level=level,
        count=count,
        timer=timer,
        details_json="{}",
        **extra,
    )


def calc(*records, catalogue=None, consistent=True):
    return project(
        catalogue or model(),
        "home",
        2,
        tuple(records),
        frozenset({"buildings"}),
        observation_consistent=consistent,
    )


def test_completed_merge_retains_ingredients_without_rebuilding_or_upgrading_them():
    p = calc(row(1000085, 1, 2))
    assert p.progress.completed == p.progress.total == 10  # 4×2 ingredients + 2 mergers
    assert p.progress.full_selected_scope
    assert sum(o.copies for o in p.objects if o.consumed) == 4
    assert all(s.state == "completed" for s in p.work)


def test_partial_merge_uses_only_remaining_physical_copies_for_next_merge():
    p = calc(row(1000085, 1), row(1000008, 1, 2))
    assert p.progress.completed == 7  # historical4 + physical2 + merge1
    future = next(s for s in p.work if s.id.startswith("merge:") and s.state == "future")
    ingredients = [s for s in p.work if s.id in future.dependencies]
    assert len(ingredients) == 2 and all(s.state == "future" for s in ingredients)
    assert p == calc(row(1000008, 1, 2), row(1000085, 1))


def test_started_merge_proves_ingredients_but_not_completed_merge_level():
    p = calc(row(1000085, 0, timer=5), row(1000008, 3, 2))
    assert dict(p.completed)["parent:2"] == 4
    assert "merge:1" not in dict(p.completed)
    active = next(s for s in p.work if s.state == "active")
    assert all(
        next(s for s in p.work if s.id == key).state == "completed" for key in active.dependencies
    )


def test_two_future_merges_reserve_disjoint_ingredients():
    p = calc(row(1000008, 2, 4))
    merges = [s for s in p.work if s.id.startswith("merge:")]
    assert len(merges) == 2
    assert merges[0].dependencies.isdisjoint(merges[1].dependencies)
    assert sum(len(s.dependencies) for s in merges) == 4


def test_impossible_physical_plus_consumed_count_is_not_full():
    p = calc(row(1000085, 1, 2), row(1000008, 3))
    assert not p.progress.full_selected_scope
    assert any("противоречит каталогу" in i for i in p.issues)
    assert not any(o.consumed for o in p.objects)


def test_untrusted_internal_marker_cannot_make_physical_copy_disappear():
    assert calc(row(1000008, 2, 4, _lineage_consumed="merge")) == calc(row(1000008, 2, 4))


def test_inconsistent_observation_does_not_derive_consumed_history():
    p = calc(row(1000085, 1, 2), consistent=False)
    assert not any(o.consumed for o in p.objects)
    assert not p.progress.full_selected_scope


def test_invalid_merge_level_does_not_fabricate_ingredient_history():
    p = calc(row(1000085, 99))
    assert not any(o.consumed for o in p.objects)
    assert not p.progress.full_selected_scope
    assert any("не доказывает поглощение" in issue for issue in p.issues)


def test_seasonal_projection_does_not_reconsume_derived_historical_rows():
    c = model()
    seasonal = replace(
        c.definitions[1],
        key="seasonal",
        data_id=1000097,
        consumes=(),
        counts=((2, 1),),
        classification="seasonal_upgradeable",
    )
    p = calc(
        row(1000085, 1, 2),
        row(1000097, 1),
        catalogue=replace(c, definitions=c.definitions + (seasonal,)),
    )
    assert not p.issues and not p.seasonal.issues
    assert p.seasonal.progress.full_selected_scope


def test_consumption_v5_roundtrip_and_v4_no_invented_recipes():
    assert decode(encode(model())) == model()
    raw = json.loads(
        encode(replace(model(), definitions=(replace(model().definitions[0], consumes=()),)))
    )
    raw["schema"] = "canonical-village-v4"
    for d in raw["catalogue"]["definitions"]:
        d.pop("consumes")
    old = decode(json.dumps(raw).encode())
    assert old.definitions[0].consumes == ()


@pytest.mark.parametrize(
    "rule",
    [
        Consumption(1, Requirement("missing", 2)),
        Consumption(1, Requirement("parent", 2, 0)),
        Consumption(1, Requirement("parent", 2, 17)),
        Consumption(1, Requirement("parent", 2), "false"),
        Consumption(1, Requirement("parent", 99)),
        Consumption(2, Requirement("parent", 2)),
    ],
)
def test_invalid_consumption_contract_rejected(rule):
    c = model()
    with pytest.raises(ValueError):
        replace(
            c, definitions=(c.definitions[0], replace(c.definitions[1], consumes=(rule,)))
        ).validate()
