"""Calendar preferences only. Archived scenarios are preserved but never applied."""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.village.models import VillageLink
from app.village.ownership import OwnershipService
from app.village.security import PrivateActor


def validate_controls(value: dict) -> dict:
    if type(value) is not dict or set(value) != {"timezone"}:
        raise ValueError("Expected calendar timezone only")
    zone = value["timezone"]
    if type(zone) is not str or not 1 <= len(zone) <= 64:
        raise ValueError("Invalid timezone")
    try:
        ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("Unknown timezone") from None
    return {"timezone": zone}


def controls(preferences: dict) -> dict:
    result = {"timezone": "Europe/Minsk"}
    for namespace in ("progress", "progress_controls", "calendar"):
        saved = preferences.get(namespace)
        if type(saved) is dict:
            try:
                result = validate_controls({"timezone": saved.get("timezone")})
            except ValueError:
                pass
    return result


class PreferencesService:
    def __init__(self, ownership: OwnershipService):
        self.ownership = ownership

    async def save_timezone(
        self, actor: PrivateActor, link_id: int, generation: str, timezone: str
    ) -> None:
        checked = validate_controls({"timezone": timezone})
        async with self.ownership.authorized_session(actor, link_id, generation) as (session, _):
            link = await session.get(VillageLink, link_id)
            assert link is not None
            link.preferences = dict(link.preferences, calendar=dict(checked, version=1))
