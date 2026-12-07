"""Real PostgreSQL workflow, synthetic public schema shapes only."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import AdminUser, OutboxMessage, Recommendation
from app.village.ingestion import ImportService
from app.village.models import (
    VillageImportPreview,
    VillageObservation,
    VillageSectionState,
    VillageStateChange,
)
from app.village.ownership import OwnershipService
from app.village.security import PersonalAccessDenied, PrivateActor

NOW = datetime(2026, 10, 1, tzinfo=UTC)
ACTOR = PrivateActor(801, 801, True)
OTHER = PrivateActor(802, 802, True)


class SyntheticVerifier:
    async def verify(self, tag, token):
        assert token == "synthetic-proof"
        return True


@pytest.fixture
async def workflow(pg_factory):
    clock = [NOW]
    ownership = OwnershipService(pg_factory, SyntheticVerifier(), clock=lambda: clock[0])
    nonce = await ownership.begin(ACTOR, "#P0LYQ2")
    account = await ownership.verify_and_link(ACTOR, nonce, "synthetic-proof")
    return ImportService(ownership), account, clock


def sample(level=2, at=NOW, **updates):
    data = {
        "tag": "#P0LYQ2",
        "timestamp": int(at.timestamp()),
        "buildings": [{"data": 1000001, "lvl": 3}],
        "heroes": [{"data": 28000000, "lvl": level}],
        "buildings2": [{"data": 1000034, "lvl": 2}],
        "equipment": [{"data": 90000061, "lvl": 1}],
    }
    data.update(updates)
    for key in ("timestamp", "tag"):
        if data.get(key) is None:
            data.pop(key, None)
    return json.dumps(data)


async def accept(service, account, raw):
    preview = await service.preview(ACTOR, account.link_id, account.generation, raw)
    result = await service.confirm(
        ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
    )
    return preview, result


async def counts(factory):
    async with factory() as session:
        return [
            await session.scalar(select(func.count()).select_from(model))
            for model in (
                VillageObservation,
                VillageSectionState,
                VillageStateChange,
                AdminUser,
                OutboxMessage,
                Recommendation,
            )
        ]


async def test_preview_confirm_retry_and_readonly(workflow, pg_factory):
    service, account, _ = workflow
    preview = await service.preview(ACTOR, account.link_id, account.generation, sample())
    assert await counts(pg_factory) == [0, 0, 0, 0, 0, 0]
    assert preview.sections == ("buildings", "heroes", "equipment", "buildings2")
    result = await service.confirm(
        ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
    )
    assert set(result.updated_sections) == set(preview.sections)
    assert await counts(pg_factory) == [1, 4, 0, 0, 0, 0]
    repeated = await service.confirm(
        ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
    )
    assert repeated.observation_id == result.observation_id and not repeated.updated_sections
    async with service.view(ACTOR, account.link_id, account.generation) as views:
        assert len(views) == 4
        assert "90000061" in next(v.records_json for v in views if v.section == "equipment")
    assert await counts(pg_factory) == [1, 4, 0, 0, 0, 0]


async def test_same_content_new_capture_refreshes_without_change(workflow, pg_factory):
    service, account, clock = workflow
    await accept(service, account, sample())
    clock[0] += timedelta(hours=1)
    await accept(service, account, sample(at=clock[0]))
    assert await counts(pg_factory) == [2, 4, 0, 0, 0, 0]
    async with service.view(ACTOR, account.link_id, account.generation) as views:
        assert all(v.source_at == clock[0] and v.revision == 2 for v in views)
    await accept(service, account, sample(at=clock[0]))
    assert await counts(pg_factory) == [2, 4, 0, 0, 0, 0]


async def test_partial_stale_unknown_and_intervals(workflow, pg_factory):
    service, account, clock = workflow
    await accept(service, account, sample())
    clock[0] += timedelta(days=35)
    await accept(
        service,
        account,
        json.dumps(
            {
                "tag": "#P0LYQ2",
                "timestamp": int(clock[0].timestamp()),
                "heroes": [{"data": 28000000, "lvl": 3}],
            }
        ),
    )
    await accept(service, account, sample(level=1, at=NOW - timedelta(days=1)))
    await accept(service, account, sample(level=99, timestamp=None))
    assert await counts(pg_factory) == [4, 4, 1, 0, 0, 0]
    async with service.view(ACTOR, account.link_id, account.generation) as views:
        hero = next(v for v in views if v.section == "heroes")
        assert json.loads(hero.records_json)[0]["level"] == 3
        assert next(v for v in views if v.section == "buildings").source_at == NOW
    async with pg_factory() as session:
        change = (await session.scalars(select(VillageStateChange))).one()
        assert (change.lower_at, change.upper_at) == (NOW, clock[0])


@pytest.mark.parametrize(
    "failure", ["actor", "generation", "hash", "nonce", "expiry", "cancel", "revoke"]
)
async def test_confirm_rejects_invalid_authority(workflow, pg_factory, failure):
    service, account, clock = workflow
    preview = await service.preview(ACTOR, account.link_id, account.generation, sample())
    actor, generation, nonce, digest = (
        ACTOR,
        account.generation,
        preview.nonce,
        preview.gameplay_hash,
    )
    if failure == "actor":
        actor = OTHER
    if failure == "generation":
        generation = "0" * 32
    if failure == "hash":
        digest = "0" * 64
    if failure == "nonce":
        nonce = "0" * 32
    if failure == "expiry":
        clock[0] += timedelta(minutes=10)
    if failure == "cancel":
        await service.cancel(ACTOR, account.link_id, account.generation, nonce)
    if failure == "revoke":
        await service.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True)
        async with pg_factory() as session:
            assert (await session.get(VillageImportPreview, nonce)).payload == {}
    with pytest.raises(PersonalAccessDenied):
        await service.confirm(actor, account.link_id, generation, nonce, digest)
    assert await counts(pg_factory) == [0, 0, 0, 0, 0, 0]


async def test_atomic_failure_retry_and_concurrent_confirm(workflow, pg_factory, monkeypatch):
    service, account, clock = workflow
    await accept(service, account, sample())
    clock[0] += timedelta(hours=1)
    preview = await service.preview(ACTOR, account.link_id, account.generation, sample(3, clock[0]))
    from app.village import ingestion

    original = ingestion.semantic_records

    def failure(records):
        raise RuntimeError("synthetic commit failure")

    monkeypatch.setattr(ingestion, "semantic_records", failure)
    with pytest.raises(RuntimeError):
        await service.confirm(
            ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
        )
    assert await counts(pg_factory) == [1, 4, 0, 0, 0, 0]
    monkeypatch.setattr(ingestion, "semantic_records", original)
    results = await asyncio.gather(
        *[
            service.confirm(
                ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
            )
            for _ in range(2)
        ]
    )
    assert results[0].observation_id == results[1].observation_id
    assert await counts(pg_factory) == [2, 4, 1, 0, 0, 0]


async def test_missing_tag_requires_explicit_identity_and_new_owner_gets_facts(
    workflow, pg_factory
):
    service, account, _ = workflow
    preview = await service.preview(ACTOR, account.link_id, account.generation, sample(tag=None))
    with pytest.raises(PersonalAccessDenied):
        await service.confirm(
            ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
        )
    await service.confirm(
        ACTOR,
        account.link_id,
        account.generation,
        preview.nonce,
        preview.gameplay_hash,
        confirm_identity=True,
    )
    await service.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True)
    nonce = await service.ownership.begin(OTHER, "#P0LYQ2")
    new = await service.ownership.verify_and_link(OTHER, nonce, "synthetic-proof")
    async with service.view(OTHER, new.link_id, new.generation) as views:
        assert len(views) == 4
    with pytest.raises(PersonalAccessDenied):
        async with service.view(ACTOR, account.link_id, account.generation):
            pytest.fail("old owner retained access")
    async with pg_factory() as session:
        done = await session.get(VillageImportPreview, preview.nonce)
        assert done.payload == {}


async def test_superseded_preview_cancellation_and_identity_flag(workflow, pg_factory):
    service, account, _ = workflow
    first = await service.preview(ACTOR, account.link_id, account.generation, sample())
    second = await service.preview(ACTOR, account.link_id, account.generation, sample())
    with pytest.raises(PersonalAccessDenied):
        await service.confirm(
            ACTOR, account.link_id, account.generation, first.nonce, first.gameplay_hash
        )
    with pytest.raises(ValueError):
        await service.confirm(
            ACTOR,
            account.link_id,
            account.generation,
            second.nonce,
            second.gameplay_hash,
            confirm_identity="false",
        )
    await service.cancel(ACTOR, account.link_id, account.generation, "0" * 32)
    await service.confirm(
        ACTOR, account.link_id, account.generation, second.nonce, second.gameplay_hash
    )
    with pytest.raises(PersonalAccessDenied):
        await service.confirm(ACTOR, account.link_id, account.generation, second.nonce, "0" * 64)
    await service.cancel(ACTOR, account.link_id, account.generation, second.nonce)
    assert await counts(pg_factory) == [1, 4, 0, 0, 0, 0]


async def test_timers_histogram_and_equal_time_do_not_invent_changes(workflow, pg_factory):
    service, account, clock = workflow
    records = [{"data": 1000008, "lvl": 2, "timer": 90}, {"data": 1000008, "lvl": 2, "timer": 100}]
    await accept(service, account, sample(buildings=records))
    clock[0] += timedelta(minutes=1)
    await accept(
        service, account, sample(at=clock[0], buildings=[{"data": 1000008, "lvl": 2, "cnt": 2}])
    )
    await accept(service, account, sample(at=clock[0], buildings=[{"data": 1000008, "lvl": 99}]))
    assert await counts(pg_factory) == [3, 4, 0, 0, 0, 0]
    async with service.view(ACTOR, account.link_id, account.generation) as views:
        assert (
            json.loads(next(v.records_json for v in views if v.section == "buildings"))[0]["level"]
            == 2
        )


async def test_group_preview_invalid_export_and_expired_cleanup(workflow, pg_factory):
    service, account, clock = workflow
    with pytest.raises(PersonalAccessDenied):
        await service.preview(
            PrivateActor(801, -100, False), account.link_id, account.generation, sample()
        )
    from app.village.export import InvalidVillageExport

    with pytest.raises(InvalidVillageExport):
        await service.preview(ACTOR, account.link_id, account.generation, "not JSON")
    preview = await service.preview(ACTOR, account.link_id, account.generation, sample())
    await service.confirm(
        ACTOR, account.link_id, account.generation, preview.nonce, preview.gameplay_hash
    )
    clock[0] += timedelta(minutes=11)
    await service.preview(ACTOR, account.link_id, account.generation, sample(at=clock[0]))
    async with pg_factory() as session:
        assert await session.get(VillageImportPreview, preview.nonce) is None
