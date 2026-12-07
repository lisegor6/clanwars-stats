"""Manually derived calendar oracles; UTC facts do not change with timezone."""

from datetime import UTC, datetime, timedelta

import pytest
from test_village_ingestion import ACTOR, NOW, OTHER, accept, counts, sample

from app.village.history import HistoryService, month_bounds
from app.village.security import PersonalAccessDenied

pytest_plugins = ("test_village_ingestion",)


@pytest.mark.parametrize(
    "year,month,zone",
    [
        (True, 1, "UTC"),
        (2026, True, "UTC"),
        (1969, 1, "UTC"),
        (2026, 13, "UTC"),
        (2026, 1, "not-a-zone"),
        (2026, 1, None),
    ],
)
def test_invalid_months(year, month, zone):
    with pytest.raises(ValueError):
        month_bounds(year, month, zone)


def test_dst_and_december_calendar_boundaries():
    start, end = month_bounds(2026, 3, "Europe/Berlin")
    assert start == datetime(2026, 2, 28, 23, tzinfo=UTC)
    assert end == datetime(2026, 3, 31, 22, tzinfo=UTC)
    assert (end - start).total_seconds() == 31 * 86400 - 3600
    assert month_bounds(2026, 12, "Europe/Minsk") == (
        datetime(2026, 11, 30, 21, tzinfo=UTC),
        datetime(2026, 12, 31, 21, tzinfo=UTC),
    )


async def test_monthly_intervals_undated_facts_and_readonly(workflow, pg_factory):
    imports, account, clock = workflow
    history = HistoryService(imports.ownership)
    await accept(imports, account, sample(at=NOW - timedelta(hours=4)))
    clock[0] = datetime(2026, 11, 1, tzinfo=UTC)
    await accept(imports, account, sample(level=3, at=clock[0]))
    await accept(imports, account, sample(level=99, timestamp=None))
    before = await counts(pg_factory)
    async with history.month(
        ACTOR, account.link_id, account.generation, 2026, 10, timezone="UTC"
    ) as october:
        assert october.observation_count == 0 and october.undated_observation_count == 1
        assert len(october.intervals) == 1
        assert october.intervals[0].crosses_month_boundary
        assert not october.intervals[0].confirmed_in_month
        assert october.completed_milestones is None
    async with history.month(
        ACTOR, account.link_id, account.generation, 2026, 11, timezone="UTC"
    ) as november:
        assert november.observation_count == 1
        assert november.intervals[0].confirmed_in_month
        assert november.intervals[0].crosses_month_boundary
    async with history.month(ACTOR, account.link_id, account.generation, 2026, 11, page=1) as empty:
        assert not empty.intervals and not empty.has_more
    assert await counts(pg_factory) == before
    with pytest.raises(PersonalAccessDenied):
        async with history.month(OTHER, account.link_id, account.generation, 2026, 11):
            pytest.fail("foreign history leaked")
    with pytest.raises(ValueError):
        async with history.month(ACTOR, account.link_id, account.generation, 2026, 11, page=True):
            pytest.fail("wrong-type page accepted")
