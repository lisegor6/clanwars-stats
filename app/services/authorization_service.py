from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, AuditEvent, Clan, ClanAdmin, OutboxDelivery, OutboxMessage


class AddClanOutcome(StrEnum):
    CREATED = "CREATED"
    ALREADY_OWNED = "ALREADY_OWNED"
    REENABLED = "REENABLED"
    EXISTS_WITHOUT_ACCESS = "EXISTS_WITHOUT_ACCESS"
    OPERATOR_REQUIRED = "OPERATOR_REQUIRED"


@dataclass(frozen=True)
class AddClanResult:
    outcome: AddClanOutcome
    clan: Clan | None


class AuthorizationService:
    """Single database policy for global and clan-scoped authorization."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bootstrap_user(
        self,
        telegram_user_id: int,
        bootstrap_ids: set[int],
        *,
        username: str | None = None,
        display_name: str | None = None,
    ) -> AdminUser | None:
        user = await self.session.scalar(
            select(AdminUser).where(AdminUser.telegram_user_id == telegram_user_id)
        )
        is_bootstrap = telegram_user_id in bootstrap_ids
        if user is None:
            if not is_bootstrap:
                return None
            user = AdminUser(
                telegram_user_id=telegram_user_id,
                username=username,
                display_name=display_name,
                is_active=True,
                is_global_operator=True,
            )
            self.session.add(user)
            await self.session.flush()
            self.session.add(
                AuditEvent(
                    actor_telegram_user_id=telegram_user_id,
                    event_type="global_operator_bootstrap",
                    details={"target": telegram_user_id, "before": False, "after": True},
                )
            )
        elif is_bootstrap:
            if not user.is_active or not user.is_global_operator:
                self.session.add(
                    AuditEvent(
                        actor_telegram_user_id=telegram_user_id,
                        event_type="global_operator_bootstrap",
                        details={
                            "target": telegram_user_id,
                            "before": user.is_global_operator,
                            "after": True,
                        },
                    )
                )
            user.is_active = True
            user.is_global_operator = True
        if not user.is_active:
            return None
        return user

    async def set_global_operator(
        self, telegram_user_id: int, enabled: bool, *, dry_run: bool
    ) -> None:
        """Host-operator CLI only; this action is not exposed to clan administrators."""
        user = await self.session.scalar(
            select(AdminUser)
            .where(AdminUser.telegram_user_id == telegram_user_id)
            .with_for_update()
        )
        if not user:
            raise ValueError("Unknown administrator")
        if dry_run:
            return
        self.session.add(
            AuditEvent(
                event_type="global_operator_changed",
                details={
                    "target": telegram_user_id,
                    "before": user.is_global_operator,
                    "after": enabled,
                    "source": "host_cli",
                },
            )
        )
        user.is_global_operator = enabled

    async def can_access_clan(self, user: AdminUser, clan_id: int) -> bool:
        if not user.is_active:
            return False
        if user.is_global_operator:
            return True
        return bool(
            await self.session.scalar(
                select(ClanAdmin.id).where(
                    ClanAdmin.clan_id == clan_id, ClanAdmin.admin_user_id == user.id
                )
            )
        )

    async def is_owner_or_operator(self, user: AdminUser, clan: Clan) -> bool:
        return bool(user.is_global_operator or clan.owner_admin_user_id == user.id)

    async def grant_admin(self, actor: AdminUser, clan: Clan, telegram_user_id: int) -> bool:
        if not await self.is_owner_or_operator(actor, clan):
            raise PermissionError("owner_or_operator_required")
        target = await self.session.scalar(
            select(AdminUser).where(AdminUser.telegram_user_id == telegram_user_id)
        )
        if target is None:
            target = AdminUser(telegram_user_id=telegram_user_id, is_active=True)
            self.session.add(target)
            await self.session.flush()
        else:
            target.is_active = True
        exists = await self.session.scalar(
            select(ClanAdmin.id).where(
                ClanAdmin.clan_id == clan.id, ClanAdmin.admin_user_id == target.id
            )
        )
        if exists:
            return False
        self.session.add(ClanAdmin(clan_id=clan.id, admin_user_id=target.id))
        self.session.add(
            AuditEvent(
                clan_id=clan.id,
                actor_telegram_user_id=actor.telegram_user_id,
                event_type="admin_granted",
                details={"target": telegram_user_id},
            )
        )
        return True

    async def revoke_admin(self, actor: AdminUser, clan: Clan, telegram_user_id: int) -> int:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": 2000000000 + clan.id}
        )
        if not await self.is_owner_or_operator(actor, clan):
            raise PermissionError("owner_or_operator_required")
        target = await self.session.scalar(
            select(AdminUser).where(AdminUser.telegram_user_id == telegram_user_id)
        )
        if target is None:
            return 0
        if clan.owner_admin_user_id == target.id:
            raise ValueError("owner_cannot_be_revoked")
        removed = await self.session.execute(
            delete(ClanAdmin).where(
                ClanAdmin.clan_id == clan.id, ClanAdmin.admin_user_id == target.id
            )
        )
        self.session.add(
            AuditEvent(
                clan_id=clan.id,
                actor_telegram_user_id=actor.telegram_user_id,
                event_type="admin_revoked",
                details={"target": telegram_user_id},
            )
        )
        job_ids = select(OutboxMessage.id).where(OutboxMessage.clan_id == clan.id)
        await self.session.execute(
            update(OutboxDelivery)
            .where(
                OutboxDelivery.outbox_message_id.in_(job_ids),
                OutboxDelivery.admin_user_id == target.id,
                OutboxDelivery.status.not_in(("SENT", "CANCELLED", "DEAD", "EXPIRED")),
            )
            .values(
                status="CANCELLED",
                next_attempt_at=None,
                last_error="Доступ к клану отозван до отправки.",
                claim_token=None,
                lease_until=None,
            )
        )
        return int(getattr(removed, "rowcount", 0) or 0)
