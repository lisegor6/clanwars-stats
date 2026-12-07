"""Bounded durable player polling, isolated from military outbox/history.

Global personal budget: at most one start/minute, one selected player per pass.
No send/notifications. Pre-fetch and pre-commit generation checks, expiring CAS
claims, and account serialization prevent an old owner/worker from committing.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.api.exceptions import (
    ClashApiMalformed,
    ClashApiNotFound,
    ClashApiPermanent,
    ClashApiUnauthorized,
    ClashApiUnavailable,
)
from app.village.canonical import Catalogue
from app.village.models import (
    VillageAccount,
    VillageLink,
    VillageProfileBudget,
    VillageProfileFact,
    VillageProfileHistoryPoint,
    VillageProfileJob,
    VillageProfileMemory,
    VillageProfileState,
)
from app.village.ownership import OwnershipService
from app.village.profile import OfficialProfile, PlayerProfileClient
from app.village.profile_history import counters, remember_high_water
from app.village.security import PersonalAccessDenied, PrivateActor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claim:
    link: int
    generation: str
    actor: int
    account: int
    tag: str
    key: str


class ProfileSync:
    def __init__(
        self,
        ownership: OwnershipService,
        client: PlayerProfileClient,
        *,
        interval_seconds: int = 21600,
        busy: Callable[[], bool] | None = None,
        catalogue: Catalogue | None = None,
    ):
        if type(interval_seconds) is not int or not 900 <= interval_seconds <= 86400:
            raise ValueError("Invalid personal polling interval")
        self.ownership, self.client = ownership, client
        self.interval = interval_seconds
        self.busy = busy or (lambda: False)
        if catalogue is not None:
            catalogue.validate()
        self.catalogue = catalogue

    async def request(self, actor: PrivateActor, link_id: int, generation: str) -> bool:
        now = self.ownership.clock()
        async with self.ownership.authorized_session(actor, link_id, generation) as (session, _):
            job = await session.get(VillageProfileJob, link_id, with_for_update=True)
            if job is None:
                job = VillageProfileJob(
                    link_id=link_id,
                    generation=generation,
                    status="PENDING",
                    next_due=now,
                    attempts=0,
                )
                session.add(job)
            elif (
                job.status == "RUNNING"
                or job.requested_at is not None
                and job.requested_at + timedelta(minutes=5) > now
            ):
                return False
            job.status, job.next_due, job.requested_at = "PENDING", now, now
            job.attempts, job.last_error = 0, None
            return True

    async def _seed(self, now: datetime) -> None:
        async with self.ownership.factory() as session, session.begin():
            links = list(
                (
                    await session.scalars(
                        select(VillageLink)
                        .outerjoin(VillageProfileJob, VillageProfileJob.link_id == VillageLink.id)
                        .where(
                            VillageLink.unlinked_at.is_(None), VillageProfileJob.link_id.is_(None)
                        )
                        .order_by(VillageLink.id)
                        .limit(10)
                    )
                ).all()
            )
            for link in links:
                jitter = int(hashlib.sha256(link.generation.encode()).hexdigest()[:8], 16) % 300
                await session.execute(
                    insert(VillageProfileJob)
                    .values(
                        link_id=link.id,
                        generation=link.generation,
                        status="PENDING",
                        next_due=now + timedelta(seconds=jitter),
                        attempts=0,
                    )
                    .on_conflict_do_nothing()
                )
            # Bounded cancellation; no historic facts are removed after unlink.
            revoked = list(
                (
                    await session.scalars(
                        select(VillageProfileJob.link_id)
                        .join(VillageLink)
                        .where(
                            VillageLink.unlinked_at.is_not(None),
                            VillageProfileJob.status.in_(("PENDING", "RUNNING", "IDLE")),
                        )
                        .limit(100)
                    )
                ).all()
            )
            if revoked:
                await session.execute(
                    update(VillageProfileJob)
                    .where(VillageProfileJob.link_id.in_(revoked))
                    .values(status="CANCELLED", claim_key=None, lease_until=None)
                )

    async def _claim(self, now: datetime) -> Claim | None:
        if self.busy():
            return None
        async with self.ownership.factory() as session, session.begin():
            # Inspect the existing war guard non-blockingly and release immediately;
            # personal HTTP never holds this guard or delays its next acquisition.
            free = await session.scalar(text("SELECT pg_try_advisory_xact_lock(1930093001)"))
            if not free:
                return None
            await session.execute(
                insert(VillageProfileBudget)
                .values(id="player", next_allowed=now)
                .on_conflict_do_nothing()
            )
            budget = await session.get(VillageProfileBudget, "player", with_for_update=True)
            assert budget is not None
            if (
                budget.next_allowed > now
                or budget.circuit_until is not None
                and budget.circuit_until > now
            ):
                return None
            row = (
                await session.execute(
                    select(VillageProfileJob, VillageLink, VillageAccount)
                    .join(VillageLink, VillageLink.id == VillageProfileJob.link_id)
                    .join(VillageAccount, VillageAccount.id == VillageLink.account_id)
                    .where(
                        VillageLink.unlinked_at.is_(None),
                        VillageProfileJob.generation == VillageLink.generation,
                        VillageProfileJob.next_due <= now,
                        or_(
                            VillageProfileJob.status.in_(("PENDING", "IDLE")),
                            (VillageProfileJob.status == "RUNNING")
                            & (VillageProfileJob.lease_until <= now),
                        ),
                    )
                    .order_by(VillageProfileJob.next_due, VillageProfileJob.link_id)
                    .with_for_update(of=VillageProfileJob, skip_locked=True)
                    .limit(1)
                )
            ).first()
            if row is None:
                return None
            job, link, account = row
            key = uuid.uuid4().hex
            job.status, job.claim_key, job.lease_until = "RUNNING", key, now + timedelta(seconds=30)
            budget.next_allowed = now + timedelta(seconds=60)
            return Claim(
                link.id, link.generation, link.telegram_user_id, account.id, account.player_tag, key
            )

    def _jitter(self, claim: Claim) -> int:
        return int(hashlib.sha256(claim.key.encode()).hexdigest()[:8], 16) % 300

    async def _success(self, claim: Claim, profile: OfficialProfile) -> None:
        now = self.ownership.clock()
        actor = PrivateActor(claim.actor, claim.actor, True)
        async with self.ownership.authorized_session(actor, claim.link, claim.generation) as (
            session,
            _,
        ):
            job = await session.get(VillageProfileJob, claim.link, with_for_update=True)
            if (
                job is None
                or job.status != "RUNNING"
                or job.claim_key != claim.key
                or job.lease_until is None
                or job.lease_until <= now
            ):
                return
            state = await session.get(VillageProfileState, claim.account)
            previous = await session.get(VillageProfileFact, state.fact_id) if state else None
            memory = (
                await session.get(VillageProfileMemory, (claim.account, self.catalogue.version))
                if self.catalogue is not None
                else None
            )
            derived = (
                remember_high_water(
                    counters(self.catalogue, json.loads(profile.payload_json), now),
                    memory.progress
                    if memory
                    else previous.payload.get("_canonical_progress")
                    if previous
                    else None,
                )
                if self.catalogue is not None
                else None
            )
            if derived is not None and self.catalogue is not None:
                if memory is None:
                    session.add(
                        VillageProfileMemory(
                            account_id=claim.account,
                            catalogue_version=self.catalogue.version,
                            progress=derived,
                        )
                    )
                else:
                    memory.progress = derived
            if (
                previous is None
                or previous.content_hash != profile.content_hash
                or derived is not None
                and previous.payload.get("_canonical_progress") != derived
            ):
                payload = json.loads(profile.payload_json)
                if derived is not None:
                    payload["_canonical_progress"] = derived
                fact = VillageProfileFact(
                    account_id=claim.account,
                    request_key=claim.key,
                    received_at=now,
                    content_hash=profile.content_hash,
                    payload=payload,
                )
                session.add(fact)
                await session.flush()
                if derived is not None:
                    session.add(VillageProfileHistoryPoint(fact_id=fact.id, progress=derived))
                if state is None:
                    state = VillageProfileState(
                        account_id=claim.account, fact_id=fact.id, checked_at=now
                    )
                    session.add(state)
                else:
                    state.fact_id = fact.id
            assert state is not None
            state.checked_at = now
            job.status, job.claim_key, job.lease_until, job.last_error, job.attempts = (
                "IDLE",
                None,
                None,
                None,
                0,
            )
            job.next_due = now + timedelta(seconds=self.interval + self._jitter(claim))

    async def _failure(self, claim: Claim, code: str, *, retry_after: float = 60) -> None:
        now = self.ownership.clock()
        actor = PrivateActor(claim.actor, claim.actor, True)
        async with self.ownership.authorized_session(actor, claim.link, claim.generation) as (
            session,
            _,
        ):
            job = await session.get(VillageProfileJob, claim.link, with_for_update=True)
            if (
                job is None
                or job.claim_key != claim.key
                or job.status != "RUNNING"
                or job.lease_until is None
                or job.lease_until <= now
            ):
                return
            job.attempts = min(job.attempts + 1, 30)
            job.last_error, job.claim_key, job.lease_until = code, None, None
            job.status = "DEAD" if code in {"NOT_FOUND", "PERMANENT"} else "PENDING"
            if not math.isfinite(retry_after):
                retry_after = 3600
            delay = max(
                60, min(86400, retry_after), min(3600, 60 * 2 ** min(job.attempts, 6))
            ) + self._jitter(claim)
            job.next_due = now + timedelta(seconds=delay)
            if code == "UNAUTHORIZED":
                budget = await session.get(VillageProfileBudget, "player", with_for_update=True)
                assert budget is not None
                budget.circuit_until = now + timedelta(hours=1)
                job.next_due = budget.circuit_until
            elif code == "UNAVAILABLE":
                budget = await session.get(VillageProfileBudget, "player", with_for_update=True)
                assert budget is not None
                budget.next_allowed = max(
                    budget.next_allowed, now + timedelta(seconds=min(86400, max(60, retry_after)))
                )

    async def run(self) -> None:
        claim = None
        try:
            async with asyncio.timeout(25):
                now = self.ownership.clock()
                await self._seed(now)
                claim = await self._claim(now)
                if claim is None:
                    return
                actor = PrivateActor(claim.actor, claim.actor, True)
                async with self.ownership.disclosure(actor, claim.link, claim.generation):
                    pass  # Before fetch; release lock so unlink never waits for network.
                try:
                    async with asyncio.timeout(10):
                        result = await self.client.get_profile(claim.tag)
                except ClashApiUnauthorized:
                    await self._failure(claim, "UNAUTHORIZED")
                except ClashApiNotFound:
                    await self._failure(claim, "NOT_FOUND")
                except ClashApiPermanent:
                    await self._failure(claim, "PERMANENT")
                except ClashApiMalformed:
                    await self._failure(claim, "MALFORMED")
                except (ClashApiUnavailable, TimeoutError) as error:
                    await self._failure(
                        claim,
                        "UNAVAILABLE",
                        retry_after=error.retry_after
                        if isinstance(error, ClashApiUnavailable)
                        else 60,
                    )
                else:
                    await self._success(claim, result)
        except PersonalAccessDenied:
            # Unlink cancels the generation. Never write data or send to the old owner.
            return
        except (SQLAlchemyError, TimeoutError):
            logger.warning("personal_profile_unavailable")  # no payload/SQL bind params
        except Exception:  # noqa: BLE001 — scheduler boundary must not log private exception bodies
            logger.warning("personal_profile_unexpected")
            if claim is not None:
                try:
                    async with asyncio.timeout(5):
                        await self._failure(claim, "UNEXPECTED")
                except (SQLAlchemyError, TimeoutError, PersonalAccessDenied):
                    logger.warning("personal_profile_recovery_unavailable")
