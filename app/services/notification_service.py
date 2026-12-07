from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, War, WarMember

THRESHOLDS = {"24h": 24 * 3600, "18h": 18 * 3600, "12h": 12 * 3600, "6h": 6 * 3600, "45m": 45 * 60}
FIRST_OBSERVATION_GRACE_SECONDS = 120


def due_threshold(
    previous_remaining: int | None,
    current_remaining: int,
    enabled: dict[str, bool],
    window_seconds: int,
) -> str | None:
    """Return at most one threshold and never replay a long downtime gap."""
    if current_remaining < 0:
        return None
    candidates = sorted(
        ((name, seconds) for name, seconds in THRESHOLDS.items() if enabled.get(name, False)),
        key=lambda item: item[1],
        reverse=True,
    )
    if previous_remaining is None:
        return next(
            (
                name
                for name, seconds in candidates
                if 0 <= seconds - current_remaining <= FIRST_OBSERVATION_GRACE_SECONDS
            ),
            None,
        )
    elapsed = previous_remaining - current_remaining
    if elapsed < 0 or elapsed > window_seconds:
        return None
    crossed = [
        name for name, seconds in candidates if current_remaining <= seconds < previous_remaining
    ]
    return crossed[0] if crossed else None


class NotificationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def reserve_notification(self, war: War, threshold: str) -> bool:
        if threshold not in THRESHOLDS:
            return False
        try:
            async with self.session.begin_nested():
                self.session.add(
                    Notification(war_id=war.id, notification_type=threshold, status="PENDING")
                )
                await self.session.flush()
            return True
        except IntegrityError:
            return False

    async def mark_sent(self, war_id: int, threshold: str) -> None:
        row = await self.session.scalar(
            select(Notification).where(
                Notification.war_id == war_id, Notification.notification_type == threshold
            )
        )
        if row:
            row.status, row.sent_at = "SENT", datetime.now(UTC)

    async def missing_text(self, war: War) -> str:
        members = (
            await self.session.scalars(select(WarMember).where(WarMember.war_id == war.id))
        ).all()
        # Precise actual count is read from persisted analytical data by the caller in richer UI; avoid roster guesses here.
        names = "\n".join(f"🔴 {member.player_name} — проверьте атаки" for member in members)
        return names or "Все участники выполнили атаки."
