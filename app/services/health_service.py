from datetime import UTC, datetime

from app.models import Clan


def health_state(clan: Clan) -> str:
    states = []
    now = datetime.now(UTC)
    for endpoint, legacy in (
        ("normal", clan.last_normal_success_at),
        ("cwl", clan.last_cwl_success_at),
    ):
        health = (clan.endpoint_health or {}).get(endpoint, {})
        success = (
            datetime.fromisoformat(health["success_at"]) if health.get("success_at") else legacy
        )
        error = (
            datetime.fromisoformat(health["error_at"])
            if health.get("error_at")
            else (clan.last_api_error_at if not clan.endpoint_health else None)
        )
        stale = success is None or (now - success).total_seconds() > max(
            300, int(clan.settings.get("polling_interval_seconds", 120)) * 3
        )
        states.append(
            "ERROR"
            if not success
            else "DEGRADED"
            if stale or (error and error >= success)
            else "OK"
        )
    if all(state == "ERROR" for state in states):
        return "ERROR"
    return "OK" if all(state == "OK" for state in states) else "DEGRADED"
