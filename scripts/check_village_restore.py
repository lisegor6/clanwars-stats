"""Ownership and unique constraint checks against a strictly disposable restore DB."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.village.facade import VillageFacade
from app.village.hall_history import HallHistoryService
from app.village.history import HistoryService
from app.village.ingestion import ImportService
from app.village.models import VillageProfileFact
from app.village.ownership import OwnershipService
from app.village.profile import parse_profile
from app.village.profile_history import ProfileHistoryService
from app.village.security import PersonalAccessDenied, PrivateActor
from app.village.upgrade_history import UpgradeHistoryService


class NeverVerify:
    async def verify(self, tag: str, token: str) -> bool:
        raise AssertionError("Restore checks must not call the live verifier")


class FakeVerifier:
    async def verify(self, tag: str, token: str) -> bool:
        assert token == "synthetic-restore-proof"
        return True


async def check(database: str, *, writes: bool = False) -> None:
    suffix = "write" if writes else "target"
    if not re.fullmatch(r"cwrestore_village_[0-9]+_[0-9]+_" + suffix, database):
        raise ValueError("Only a named disposable restore target is permitted")
    original = os.environ["TEST_DATABASE_URL"]
    parts = urlsplit(original)
    if parts.hostname != "test-postgres" or parts.path != "/clanwars_test":
        raise ValueError("Only the isolated verification service is permitted")
    engine = create_async_engine(urlunsplit(parts._replace(path="/" + database)))
    factory = async_sessionmaker(engine, expire_on_commit=False)
    service = OwnershipService(
        factory, NeverVerify(), clock=lambda: datetime(2026, 10, 1, 12, tzinfo=UTC)
    )
    try:
        if writes:
            service = OwnershipService(factory, FakeVerifier(), clock=service.clock)
            for tag in ("#Q2L0Y2", "#Q2L0Y8"):
                async with factory() as session, session.begin():
                    user_id: int = (
                        await session.execute(
                            text(
                                "INSERT INTO village_users DEFAULT VALUES RETURNING telegram_user_id"
                            )
                        )
                    ).scalar_one()
                assert user_id > 714
                actor = PrivateActor(user_id, user_id, True)
                nonce = await service.begin(actor, tag)
                account = await service.verify_and_link(actor, nonce, "synthetic-restore-proof")
                assert account.account_id > 2 and account.link_id > 3
                profile = parse_profile(
                    json.dumps({"tag": tag, "name": "Restore synthetic"}).encode(), tag
                )
                async with factory() as session, session.begin():
                    fact = VillageProfileFact(
                        account_id=account.account_id,
                        request_key=account.generation,
                        received_at=service.clock(),
                        content_hash=profile.content_hash,
                        payload=json.loads(profile.payload_json),
                    )
                    session.add(fact)
                    await session.flush()
                    assert fact.id > 2
                nonce = await service.begin(actor, tag)
                repeated = await service.verify_and_link(actor, nonce, "synthetic-restore-proof")
                assert repeated == account
                imports = ImportService(service)
                for level, capture in (
                    (2, int(service.clock().timestamp()) - 60),
                    (3, int(service.clock().timestamp())),
                ):
                    preview = await imports.preview(
                        actor,
                        account.link_id,
                        account.generation,
                        json.dumps(
                            {
                                "tag": tag,
                                "timestamp": capture,
                                "heroes": [{"data": 28000000, "lvl": level}],
                            }
                        ),
                    )
                    imported = await imports.confirm(
                        actor,
                        account.link_id,
                        account.generation,
                        preview.nonce,
                        preview.gameplay_hash,
                    )
                    assert imported.observation_id > 2
                async with imports.view(actor, account.link_id, account.generation) as states:
                    assert len(states) == 1 and states[0].revision == 2
                async with HistoryService(service).month(
                    actor, account.link_id, account.generation, 2026, 10
                ) as history:
                    assert history.observation_count == 2 and len(history.intervals) == 1
                    assert history.intervals[0].quality == "OBSERVED"
                await service.unlink(actor, account.link_id, account.generation, confirmed=True)
                try:
                    async with service.disclosure(actor, account.link_id, account.generation):
                        raise AssertionError("Revoked post-restore account leaked")
                except PersonalAccessDenied:
                    pass
            print("restored default-ID writes/idempotent link/revoke: PASS")
            return
        owner = PrivateActor(712, 712, True)
        archived = PrivateActor(711, 711, True)
        active = await service.accounts(owner)
        assert len(active) == 1 and active[0].account_id == 1
        assert [a.account_id for a in await service.accounts(archived)] == [2]
        async with service.disclosure(owner, 2, "b" * 32) as result:
            assert result.account_id == 1
        async with VillageFacade(service).view(owner, 2, "b" * 32, "home") as view:
            assert view.profile_json is not None
            assert json.loads(view.profile_json)["name"] == "Синтетический профиль 😀"
            assert view.profile_checked_at is not None
            preferences = json.loads(view.settings_json)
            assert preferences["scenario"]["time_discount"] == "10.25"
            rates = preferences["discount_controls"]
            assert rates["home"]["hero"] == {"cost": 20, "time": 10}
            assert rates["builder"]["hero"] == {"cost": 0, "time": 0}
        async with ImportService(service).view(owner, 2, "b" * 32) as states:
            assert len(states) == 1 and states[0].section == "heroes"
            assert json.loads(states[0].records_json)[0]["level"] == 3
        async with HistoryService(service).month(owner, 2, "b" * 32, 2026, 10) as history:
            assert history.observation_count == 1 and len(history.intervals) == 1
        async with UpgradeHistoryService(service).month(
            owner, 2, "b" * 32, "home", 2026, 10, "UTC", catalogue="synthetic-restore-v1"
        ) as completed:
            assert len(completed.intervals) == 1
            assert completed.uncertain_total == 1 and completed.confirmed_total == 0
            assert completed.intervals[0].completed == (("hero:3", 1),)
            assert completed.categories == (("heroes", 0, 1),)
        async with ProfileHistoryService(service).page(
            owner, 2, "b" * 32, "home", "synthetic-restore-v1"
        ) as api_history:
            assert len(api_history.changes) == 1
            assert api_history.changes[0].change.completed == (("hero:3", 1),)
        async with HallHistoryService(service).episodes(owner, 2, "b" * 32, "home") as halls:
            assert len(halls.episodes) == 1
            assert halls.episodes[0].hall == 13 and halls.episodes[0].start_lower is None
            assert halls.episodes[0].full_upper is None
        for actor, link, generation in (
            (archived, 1, "a" * 32),
            (archived, 2, "b" * 32),
            (owner, 2, "a" * 32),
            (PrivateActor(9001, 9001, True), 2, "b" * 32),
        ):
            try:
                async with service.disclosure(actor, link, generation):
                    raise AssertionError("Restored ownership leaked")
            except PersonalAccessDenied:
                pass
        # Rollback the attempted insert; contents remain identical after checks.
        try:
            async with factory() as session, session.begin():
                await session.execute(
                    text("""INSERT INTO village_links
                    (id,account_id,telegram_user_id,generation,linked_at,preferences)
                    VALUES(100,1,713,'dddddddddddddddddddddddddddddddd','2026-10-01T12:00:00Z','{}')""")
                )
        except IntegrityError as error:
            assert "uq_village_active_owner" in str(error)
        else:
            raise AssertionError("Restored unique active-owner constraint is absent")
    finally:
        await engine.dispose()
    print("deterministic restore ownership/access/unique constraint: PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--writes", action="store_true")
    args = parser.parse_args()
    asyncio.run(check(os.environ["VILLAGE_RESTORE_TARGET"], writes=args.writes))
