from app.services.cwl_service import cwl_perspective
from app.services.notification_service import due_threshold


def test_cwl_perspective_skips_foreign_war_and_handles_opponent_side():
    payload = {
        "clan": {"tag": "#A", "members": [{"tag": "#PA"}]},
        "opponent": {"tag": "#B", "members": [{"tag": "#PB"}]},
    }
    assert cwl_perspective("#C", payload) is None
    sides = cwl_perspective("#B", payload)
    assert sides is not None
    own, opponent = sides
    assert own["tag"] == "#B" and opponent["tag"] == "#A"


def test_notification_crossing_rule_does_not_backfill_thresholds():
    enabled = {name: True for name in ("24h", "18h", "12h", "6h", "45m")}
    assert due_threshold(25 * 3600, 10 * 3600, enabled, 300) is None
    assert due_threshold(6 * 3600 + 60, 6 * 3600 - 60, enabled, 300) == "6h"
    assert due_threshold(None, 10 * 3600, enabled, 300) is None
    assert due_threshold(None, 24 * 3600 - 30, enabled, 300) == "24h"
