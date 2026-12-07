"""Hand-calculated synthetic milestones; NOT actual game levels or prices."""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.village.calculations import (
    Milestone,
    ObjectProgress,
    display_percent,
    progress,
)


def obj(**changes):
    return replace(
        ObjectProgress(
            "walls",
            "walls",
            (
                Milestone("one", (("gold", 10),)),
                Milestone("two", (), (("gold", 20), ("elixir", 20))),
                Milestone("three", (("gold", 30),)),
            ),
            frozenset({"one"}),
            copies=3,
        ),
        **changes,
    )


def test_weighted_completed_steps_and_equipment_scope():
    objects = (
        obj(),
        obj(id="hero", category="heroes", copies=1, completed=frozenset({"one", "two"})),
        obj(id="gear", category="equipment", completed=frozenset({"one", "two", "three"})),
    )
    r = progress(objects, scope_complete=True, catalogue_verified=True)
    assert (r.completed, r.total, r.remaining) == (5, 12, 7)
    assert r.exact_percent == Decimal(5) * 100 / 12 and not r.full_selected_scope
    assert objects[2].category == "equipment"  # no source mutation
    assert display_percent(Decimal("99.9999")) == "99.99%"


@pytest.mark.parametrize(
    "scope,verified,known", [(False, True, True), (True, False, True), (True, True, False)]
)
def test_unknown_or_unapproved_data_never_exact_or_full(scope, verified, known):
    r = progress(
        (obj(state_known=known, completed=frozenset({"one", "two", "three"})),),
        scope_complete=scope,
        catalogue_verified=verified,
    )
    assert r.exact_percent is None and not r.full_selected_scope


def test_zero_denominator_not_full_and_completed_full_requires_scope():
    assert progress((), scope_complete=True, catalogue_verified=True).known_percent is None
    assert not progress(
        (obj(steps=(), completed=frozenset()),), scope_complete=True, catalogue_verified=True
    ).full_selected_scope
    assert progress(
        (obj(completed=frozenset({"one", "two", "three"})),),
        scope_complete=True,
        catalogue_verified=True,
    ).full_selected_scope
    assert display_percent(None) == "?"
    assert display_percent(Decimal(100)) == "100.00%"


@pytest.mark.parametrize("number", [Decimal(-1), Decimal(101), Decimal("NaN")])
def test_bad_percent(number):
    with pytest.raises(ValueError):
        display_percent(number)


def test_active_paid_not_completed_or_future_cost_and_wall_alternatives():
    item = obj(paid_active=frozenset({"three"}))
    r = progress((item,), scope_complete=True, catalogue_verified=True)
    assert r.remaining == 6  # paid is still unfinished


@pytest.mark.parametrize(
    "changes",
    [
        {"copies": 0},
        {"copies": True},
        {"copies": -1},
        {"id": ""},
        {"category": ""},
        {"completed": frozenset({"unknown"})},
        {"paid_active": frozenset({"one"})},
        {"steps": (Milestone("one", (("gold", -1),)),)},
        {"steps": (Milestone("one", (("gold", 1), ("gold", 2))),)},
        {"steps": (Milestone("one", (("💰", 1),)),)},
        {"steps": (Milestone("one", ()), Milestone("one", ()))},
    ],
)
def test_invalid_progress_inputs(changes):
    with pytest.raises(ValueError):
        progress((obj(**changes),), scope_complete=True, catalogue_verified=True)


def test_duplicate_objects_rejected():
    with pytest.raises(ValueError):
        progress((obj(), obj()), scope_complete=True, catalogue_verified=True)
