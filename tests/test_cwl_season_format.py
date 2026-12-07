"""Regression cases for dated live season IDs; not run for this deployment."""

import pytest

from app.api.exceptions import ClashApiMalformed
from app.api.war_validation import validate_group


@pytest.mark.parametrize("season", ["2026-10", "2026-10-02", "2024-02-29"])
def test_accepts_month_or_valid_dated_season_without_rewriting(season):
    payload = {"season": season, "state": "preparation", "rounds": [], "clans": []}
    validate_group(payload)
    assert payload["season"] == season


@pytest.mark.parametrize(
    "season",
    [None, 20261002, "2026-13", "2026-10-00", "2026-10-32", "2026-02-29",
     "2026-04-31", "0000-10-02", "2026-10-2", "2026-10-02T00:00:00Z", "2026-10-02 "],
)
def test_rejects_invalid_season(season):
    payload = {"season": season, "state": "preparation", "rounds": [], "clans": []}
    with pytest.raises(ClashApiMalformed, match="Invalid league season"):
        validate_group(payload)
