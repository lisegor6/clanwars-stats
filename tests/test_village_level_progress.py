"""Owner's simplified level/max metric: no prices, ETA, equipment or helpers."""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.village.canonical import Catalogue, Definition, Transition, project


def test_initial_level_is_numeric_level_not_one_unlock_and_active_not_completed():
    d = Definition(
        "hero",
        28000005,
        "builder",
        "heroes2",
        "heroes",
        "Synthetic",
        "level",
        ((8, 1),),
        tuple(Transition(n, 8, None, None, None) for n in range(15, 21)),
        ("synthetic",),
    )
    c = Catalogue("level-test", (d,), (("builder", 8, True),))
    r = {
        "section": "heroes2",
        "data_id": d.data_id,
        "level": 15,
        "timer": 300,
        "count": 1,
        "details_json": "{}",
    }
    p = project(
        c,
        "builder",
        8,
        (r,),
        frozenset({"heroes2"}),
        observation_consistent=True,
        level_progress=True,
    )
    assert (p.progress.completed, p.progress.total, p.progress.exact_percent) == (
        15,
        20,
        Decimal(75),
    )
    assert p.objects[0].active_target == 16


def test_copies_weight_levels_and_prices_do_not_change_percent():
    d = Definition(
        "wall",
        1000010,
        "home",
        "buildings",
        "walls",
        "Synthetic",
        "level",
        ((2, 3),),
        tuple(Transition(n, 2, None, None, None) for n in range(1, 5)),
        ("synthetic",),
    )

    def calc(definition):
        return project(
            Catalogue("level-test", (definition,), (("home", 2, True),)),
            "home",
            2,
            tuple(
                {
                    "section": "buildings",
                    "data_id": d.data_id,
                    "level": n,
                    "count": count,
                    "timer": None,
                    "details_json": "{}",
                }
                for n, count in ((2, 2), (4, 1))
            ),
            frozenset({"buildings"}),
            observation_consistent=True,
            level_progress=True,
        )

    p = calc(d)
    assert (p.progress.completed, p.progress.total) == (8, 12)
    costly = replace(
        d, transitions=tuple(replace(t, resources=(("gold", 999999),)) for t in d.transitions)
    )
    assert calc(costly).progress == p.progress


def test_helpers_absent_or_unknown_do_not_affect_progress():
    d = Definition(
        "wall",
        1000010,
        "home",
        "buildings",
        "walls",
        "Synthetic",
        "level",
        ((2, 1),),
        (Transition(1, 2, None, None, None),),
        ("synthetic",),
    )
    helper = replace(
        d,
        key="helper",
        data_id=93000000,
        category="helpers",
        section="helpers",
        issues=("unknown",),
    )
    c = Catalogue("level-test", (d, helper), (("home", 2, True),))
    rows = (
        {
            "section": "buildings",
            "data_id": d.data_id,
            "level": 1,
            "count": 1,
            "timer": None,
            "details_json": "{}",
        },
        {
            "section": "helpers",
            "data_id": 93000999,
            "level": 99,
            "count": 1,
            "timer": None,
            "details_json": "{}",
        },
    )
    p = project(
        c,
        "home",
        2,
        rows,
        frozenset({"buildings"}),
        observation_consistent=True,
        level_progress=True,
    )
    assert p.progress.full_selected_scope and p.progress.exact_percent == 100
    assert len(p.objects) == 1


def test_unbounded_sparse_maximum_is_rejected_before_level_range_allocation():
    d = Definition(
        "bad",
        1000010,
        "home",
        "buildings",
        "walls",
        "Synthetic",
        "level",
        ((2, 1),),
        (Transition(2**63 - 1, 2, None, None, None),),
        ("synthetic",),
    )
    with pytest.raises(ValueError, match="bounded level metric"):
        Catalogue("invalid", (d,), (("home", 2, True),)).validate()
