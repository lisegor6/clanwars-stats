from dataclasses import replace

import pytest
from test_village_canonical import record, tower

from app.village.canonical import Catalogue, Transition, project
from app.village.catalogue import decode, encode


def camps():
    return tower(
        village="builder",
        section="buildings2",
        category="army_buildings",
        counts=((1, 1), (2, 2), (3, 3)),
        transitions=(Transition(1, 1, None, None, "builders"),),
        instances=(
            Transition(1, 1, (), 0, None, kind="construction"),
            Transition(1, 2, (("builder_elixir", 100),), 10, "builders", kind="construction"),
            Transition(1, 3, (("builder_elixir", 1000),), 100, "builders", kind="construction"),
        ),
    )


def calculate(records, hall=3):
    return project(
        Catalogue("synthetic-camps", (camps(),), (("builder", hall, True),)),
        "builder",
        hall,
        tuple(dict(r, section="buildings2") for r in records),
        frozenset({"buildings2"}),
        observation_consistent=True,
    )


def test_two_completed_camps_do_not_price_missing_third_as_the_free_first():
    p = calculate([record(1, 2)])
    assert p.progress.exact_percent < 100
    assert p.progress.completed == 2 and p.progress.total == 3


def test_free_and_paid_construction_are_milestones_not_imaginary_levels():
    p = calculate([])
    assert p.completed == ()
    assert p.progress.total == 3
    assert calculate([record(1, 3)]).progress.full_selected_scope
    assert calculate([record(1, 2)], hall=2).progress.full_selected_scope


def test_active_ordinal_is_already_paid_without_changing_completed_count():
    p = calculate([record(1, 2), record(0, timer=7)])
    assert p.progress.completed == 2


def test_codec_preserves_each_construction_ordinal():
    c = Catalogue("synthetic-camps", (camps(),), (("builder", 3, True),))
    assert decode(encode(c)) == c


def test_ordinal_acquisition_does_not_replace_subsequent_defensive_levels():
    d = replace(
        camps(),
        transitions=(
            Transition(1, 1, None, None, "builders"),
            Transition(2, 3, (("builder_gold", 50),), 5, "builders"),
        ),
    )
    c = Catalogue("synthetic-levelled-camps", (d,), (("builder", 3, True),))
    c.validate()
    p = project(
        c,
        "builder",
        3,
        (dict(record(2, 2), section="buildings2"),),
        frozenset({"buildings2"}),
        observation_consistent=True,
    )
    assert p.progress.completed == 4 and p.progress.total == 6
    # The two already acquired copies never re-pay their ordinal costs.
    assert len({step.id for step in p.work}) == 6
    assert decode(encode(c)) == c


def test_contradictory_count_never_indexes_past_last_construction_ordinal():
    p = calculate([record(1, 4)])
    assert p.progress.exact_percent is None
    assert p.issues and not p.progress.full_selected_scope


@pytest.mark.parametrize(
    "change",
    [
        {"counts": ((1, 2),)},
        {"branch": "weapon"},
        {"instances": (Transition(2, 1, (), 0, None),)},
        {"instances": (Transition(1, 2, (), 0, None), Transition(1, 1, (), 0, None))},
    ],
)
def test_inconsistent_ordinal_model_is_rejected(change):
    with pytest.raises(ValueError):
        Catalogue("synthetic", (replace(camps(), **change),), ()).validate()
