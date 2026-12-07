from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.clash_client import ClashApiClient
from app.village.models import (
    VillageAccount,
    VillageImportPreview,
    VillageLink,
    VillageProfileJob,
    VillageUser,
    VillageVerificationFlow,
    VillageVerificationLimit,
)
from app.village.security import OwnedAccount, PersonalAccessDenied, PrivateActor
from app.village.verification import VerificationUnavailable


class Verifier(Protocol):
    async def verify(self, player_tag: str, token: str) -> bool: ...


async def lock_scope(session: AsyncSession, scope: str) -> None:
    key = int.from_bytes(
        hashlib.sha256(f"village:{scope}".encode()).digest()[:8], "big", signed=True
    )
    await session.execute(text("SELECT pg_advisory_xact_lock(CAST(:key AS bigint))"), {"key": key})


def owned(link: VillageLink, account: VillageAccount) -> OwnedAccount:
    return OwnedAccount(link.id, account.id, account.player_tag, link.generation)


class OwnershipService:
    """PostgreSQL-gated ownership. No military tables, raw tokens or global roles."""

    def __init__(
        self,
        factory: async_sessionmaker,
        verifier: Verifier,
        *,
        clock: Callable[[], datetime] | None = None,
        disclosure_seconds: int = 15,
    ) -> None:
        self.factory = factory
        self.verifier = verifier
        self.clock = clock or (lambda: datetime.now(UTC))
        if type(disclosure_seconds) is not int or not 1 <= disclosure_seconds <= 60:
            raise ValueError("Invalid disclosure timeout")
        self.disclosure_seconds = disclosure_seconds

    async def begin(self, actor: PrivateActor, raw_tag: str) -> str:
        actor.require()
        tag = ClashApiClient.normalized_tag(raw_tag)
        nonce = uuid.uuid4().hex
        async with self.factory() as session, session.begin():
            await lock_scope(session, f"actor:{actor.user_id}")
            await session.execute(
                insert(VillageUser).values(telegram_user_id=actor.user_id).on_conflict_do_nothing()
            )
            await session.execute(
                insert(VillageVerificationFlow)
                .values(
                    telegram_user_id=actor.user_id,
                    player_tag=tag,
                    nonce=nonce,
                    expires_at=self.clock() + timedelta(minutes=5),
                    status="PENDING",
                )
                .on_conflict_do_update(
                    index_elements=[VillageVerificationFlow.telegram_user_id],
                    set_={
                        "player_tag": tag,
                        "nonce": nonce,
                        "expires_at": self.clock() + timedelta(minutes=5),
                        "status": "PENDING",
                    },
                )
            )
        return nonce

    async def cancel(self, actor: PrivateActor) -> None:
        actor.require()
        async with self.factory() as session, session.begin():
            await lock_scope(session, f"actor:{actor.user_id}")
            flow = await session.get(VillageVerificationFlow, actor.user_id)
            if flow:
                flow.status = "CANCELLED"

    async def _rate_limit(self, session: AsyncSession, actor_id: int, tag: str) -> None:
        now = self.clock()
        buckets = {f"actor:{actor_id}": 10, f"tag:{tag}": 5}
        for bucket in sorted(buckets):
            await lock_scope(session, f"rate:{bucket}")
            limit = await session.get(VillageVerificationLimit, bucket)
            if limit is None:
                limit = VillageVerificationLimit(bucket=bucket, window_start=now, attempts=0)
                session.add(limit)
            elif now >= limit.window_start + timedelta(minutes=10):
                limit.window_start, limit.attempts = now, 0
            if limit.attempts >= buckets[bucket]:
                raise PersonalAccessDenied("Слишком много проверок. Попробуйте позже.")
            limit.attempts += 1

    async def verify_and_link(self, actor: PrivateActor, nonce: str, token: str) -> OwnedAccount:
        actor.require()
        # Reserve flow/counters before network; never put token in session/FSM.
        async with self.factory() as session, session.begin():
            await lock_scope(session, f"actor:{actor.user_id}")
            flow = await session.get(VillageVerificationFlow, actor.user_id)
            if (
                not flow
                or flow.nonce != nonce
                or flow.status != "PENDING"
                or flow.expires_at <= self.clock()
            ):
                raise PersonalAccessDenied("Проверка устарела. Начните привязку заново.")
            tag = flow.player_tag
            await self._rate_limit(session, actor.user_id, tag)
            flow.status = "VERIFYING"
        try:
            verified = await self.verifier.verify(tag, token)
        except VerificationUnavailable:
            await self._cancel_nonce(actor, nonce)
            raise
        # Cancellation/new flow/unlink during network invalidates this reservation.
        async with self.factory() as session, session.begin():
            await lock_scope(session, f"actor:{actor.user_id}")
            flow = await session.get(VillageVerificationFlow, actor.user_id)
            if (
                not flow
                or flow.nonce != nonce
                or flow.status != "VERIFYING"
                or flow.expires_at <= self.clock()
            ):
                raise PersonalAccessDenied("Проверка устарела. Начните привязку заново.")
            flow.status = "DONE"
            if verified is not True:
                result = None
            else:
                await lock_scope(session, f"tag:{tag}")
                await session.execute(
                    insert(VillageAccount).values(player_tag=tag).on_conflict_do_nothing()
                )
                account = (
                    await session.scalars(
                        select(VillageAccount).where(VillageAccount.player_tag == tag)
                    )
                ).one()
                await lock_scope(session, f"account:{account.id}")
                existing = (
                    await session.scalars(
                        select(VillageLink).where(
                            VillageLink.account_id == account.id, VillageLink.unlinked_at.is_(None)
                        )
                    )
                ).one_or_none()
                if existing and existing.telegram_user_id != actor.user_id:
                    result = None
                elif existing:
                    result = owned(existing, account)
                else:
                    link = VillageLink(
                        account_id=account.id,
                        telegram_user_id=actor.user_id,
                        generation=uuid.uuid4().hex,
                        linked_at=self.clock(),
                        preferences={},
                    )
                    session.add(link)
                    await session.flush()
                    result = owned(link, account)
        if result is None:
            raise PersonalAccessDenied("Привязка не подтверждена. Доступ не предоставлен.")
        return result

    async def _cancel_nonce(self, actor: PrivateActor, nonce: str) -> None:
        async with self.factory() as session, session.begin():
            await lock_scope(session, f"actor:{actor.user_id}")
            flow = await session.get(VillageVerificationFlow, actor.user_id)
            if flow and flow.nonce == nonce:
                flow.status = "CANCELLED"

    async def accounts(self, actor: PrivateActor) -> tuple[OwnedAccount, ...]:
        actor.require()
        async with self.factory() as session:
            rows = await session.execute(
                select(VillageLink, VillageAccount)
                .join(VillageAccount)
                .where(
                    VillageLink.telegram_user_id == actor.user_id, VillageLink.unlinked_at.is_(None)
                )
                .order_by(VillageLink.id)
            )
            return tuple(owned(link, account) for link, account in rows)

    @asynccontextmanager
    async def account_list(
        self, actor: PrivateActor, page: int = 0
    ) -> AsyncIterator[tuple[OwnedAccount, ...]]:
        actor.require()
        if type(page) is not int or not 0 <= page <= 10000:
            raise ValueError("Invalid account page")
        async with (
            asyncio.timeout(self.disclosure_seconds),
            self.factory() as session,
            session.begin(),
        ):
            await lock_scope(session, f"actor:{actor.user_id}")
            rows = await session.execute(
                select(VillageLink, VillageAccount)
                .join(VillageAccount)
                .where(
                    VillageLink.telegram_user_id == actor.user_id,
                    VillageLink.unlinked_at.is_(None),
                )
                .order_by(VillageLink.id)
                .offset(page * 10)
                .limit(11)
            )
            yield tuple(owned(link, account) for link, account in rows)

    @asynccontextmanager
    async def disclosure(
        self, actor: PrivateActor, link_id: int, generation: str
    ) -> AsyncIterator[OwnedAccount]:
        """Keep this gate through render/send/import commit, not just DTO retrieval.

        Unlink waits for an already-authorized disclosure to finish. After unlink
        commits no old generation can enter the gate. Render/cache never bypass it.
        View uses SELECT/advisory locks only; no user insertion/API/game writes.
        """
        async with self.authorized_session(actor, link_id, generation) as (_, account):
            yield account

    @asynccontextmanager
    async def authorized_session(
        self, actor: PrivateActor, link_id: int, generation: str
    ) -> AsyncIterator[tuple[AsyncSession, OwnedAccount]]:
        """One account lock shared by disclosure and atomic personal mutations."""
        actor.require()
        async with (
            asyncio.timeout(self.disclosure_seconds),
            self.factory() as session,
            session.begin(),
        ):
            first = await session.get(VillageLink, link_id)
            if not first or first.telegram_user_id != actor.user_id:
                raise PersonalAccessDenied("Личный аккаунт недоступен.")
            await lock_scope(session, f"account:{first.account_id}")
            await session.refresh(first)
            if first.unlinked_at is not None or first.generation != generation:
                raise PersonalAccessDenied("Личный аккаунт недоступен.")
            account = await session.get(VillageAccount, first.account_id)
            assert account is not None  # FK RESTRICT guarantees account existence.
            yield session, owned(first, account)

    async def unlink(
        self, actor: PrivateActor, link_id: int, generation: str, *, confirmed: bool
    ) -> None:
        actor.require()
        if confirmed is not True:
            raise PersonalAccessDenied("Отвязка требует подтверждения.")
        async with self.factory() as session, session.begin():
            await lock_scope(session, f"actor:{actor.user_id}")
            link = await session.get(VillageLink, link_id)
            if not link or link.telegram_user_id != actor.user_id:
                raise PersonalAccessDenied("Личный аккаунт недоступен.")
            await lock_scope(session, f"account:{link.account_id}")
            await session.refresh(link)
            if link.unlinked_at is not None or link.generation != generation:
                raise PersonalAccessDenied("Личный аккаунт недоступен.")
            link.unlinked_at = self.clock()
            await session.execute(
                update(VillageProfileJob)
                .where(VillageProfileJob.link_id == link.id)
                .values(status="CANCELLED", claim_key=None, lease_until=None)
            )
            await session.execute(
                update(VillageImportPreview)
                .where(
                    VillageImportPreview.link_id == link.id,
                    VillageImportPreview.status == "PENDING",
                )
                .values(status="CANCELLED", payload={})
            )
            flow = await session.get(VillageVerificationFlow, actor.user_id)
            if flow:
                flow.status = "CANCELLED"
