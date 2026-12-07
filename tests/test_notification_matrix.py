import pytest

from app.services.notification_service import THRESHOLDS, due_threshold


@pytest.mark.parametrize(("name", "seconds"), THRESHOLDS.items())
def test_each_notification_threshold_is_detected_on_a_small_crossing(name, seconds):
    enabled = {item: True for item in THRESHOLDS}
    assert due_threshold(seconds + 60, seconds - 60, enabled, 300) == name


@pytest.mark.parametrize("current", [23 * 3600, 10 * 3600, 60 * 60])
def test_first_observation_does_not_replay_historical_thresholds(current):
    enabled = {item: True for item in THRESHOLDS}
    assert due_threshold(None, current, enabled, 300) is None


@pytest.mark.parametrize(
    ("previous", "current"),
    [
        (25 * 3600, 5 * 3600),  # Long downtime crosses several thresholds.
        (6 * 3600 - 60, 6 * 3600 - 120),  # Repeated poll below the threshold.
        (5 * 3600, 6 * 3600),  # API time moves backwards/upwards.
    ],
)
def test_notification_does_not_send_for_unsafe_time_transitions(previous, current):
    enabled = {item: True for item in THRESHOLDS}
    assert due_threshold(previous, current, enabled, 300) is None


def test_disabled_threshold_is_not_selected():
    enabled = {item: False for item in THRESHOLDS}
    assert due_threshold(6 * 3600 + 60, 6 * 3600 - 60, enabled, 300) is None


@pytest.mark.parametrize("polling_interval", [120, 300, 900, 3600, 7200])
def test_first_observation_at_ten_hours_never_sends_stale_twelve_hour_notice(
    polling_interval,
):
    enabled = {item: True for item in THRESHOLDS}
    assert due_threshold(None, 10 * 3600, enabled, polling_interval) is None


@pytest.mark.parametrize("polling_interval", [120, 300, 900, 3600, 7200])
def test_first_observation_only_allows_a_small_clock_skew(polling_interval):
    enabled = {item: True for item in THRESHOLDS}
    assert due_threshold(None, 12 * 3600 - 60, enabled, polling_interval) == "12h"
    assert due_threshold(None, 12 * 3600 - 121, enabled, polling_interval) is None
