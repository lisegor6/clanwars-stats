"""Independent level-release regressions; synthetic states, no tokens or live API."""

from datetime import UTC, datetime
from types import SimpleNamespace

from test_village_consumption import model, row
from test_village_hall_episodes import catalogue
from test_village_profile_projection import payload

from app.village.canonical import Catalogue, Definition, Transition, project
from app.village.profile_history import counters, observed_delta, remember_high_water
from app.village.upgrade_history import fact, observed_progress

NOW = datetime(2026, 10, 2, tzinfo=UTC)


def test_current_hall_levels_remain_known_during_promotion():
    hall = Definition(
        "hall",
        1000001,
        "home",
        "buildings",
        "hall",
        "Town Hall",
        "level",
        ((1, 1), (2, 1)),
        (Transition(1, 1, None, None, None), Transition(2, 2, None, None, None)),
        ("synthetic",),
    )
    p = project(
        Catalogue("audit-hall", (hall,), (("home", 1, True),)),
        "home",
        1,
        (
            {
                "section": "buildings",
                "data_id": 1000001,
                "level": 1,
                "count": 1,
                "timer": 60,
                "details_json": "{}",
            },
        ),
        frozenset({"buildings"}),
        observation_consistent=True,
        level_progress=True,
    )
    assert p.progress.exact_percent == 100
    assert (p.progress.completed, p.progress.total) == (1, 1)


def merged_projection():
    return project(
        model(),
        "home",
        2,
        (row(1000085, 1, 2),),
        frozenset({"buildings"}),
        observation_consistent=True,
        level_progress=True,
    )


def test_maxed_counts_do_not_count_consumed_predecessors_as_current_objects():
    p = merged_projection()
    assert (p.progress.completed, p.progress.total) == (2, 2)
    assert sum(fact(p)["observed_progress"]["maxed"].values()) == 2


def test_valid_level_projection_produces_readable_monthly_summary():
    summary = observed_progress(
        SimpleNamespace(payload=fact(merged_projection()), source_at=NOW), True
    )
    assert summary is not None and summary.completed == 2


def test_missing_village_does_not_reset_api_high_water_and_duplicate_recovery():
    c = catalogue()
    original = remember_high_water(counters(c, payload(3), NOW), None)
    missing = remember_high_water(counters(c, {}, NOW), original)
    rollback = remember_high_water(counters(c, payload(2), NOW), missing)
    recovery = remember_high_water(counters(c, payload(3), NOW), rollback)
    assert (
        observed_delta(rollback["villages"]["home"], recovery["villages"]["home"]).completed == ()
    )
