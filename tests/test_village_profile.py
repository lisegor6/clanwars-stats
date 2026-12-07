"""Official response shape with synthetic account facts; no user export/token."""

import asyncio
import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from test_village_ingestion import ACTOR, accept, counts, sample

from app.api.exceptions import (
    ClashApiMalformed,
    ClashApiNotFound,
    ClashApiPermanent,
    ClashApiUnauthorized,
    ClashApiUnavailable,
)
from app.village.facade import VillageFacade
from app.village.models import (
    VillageProfileBudget,
    VillageProfileFact,
    VillageProfileJob,
    VillageProfileState,
)
from app.village.profile import PlayerProfileClient, parse_profile
from app.village.profile_sync import ProfileSync
from app.village.security import PersonalAccessDenied

pytest_plugins = ("test_village_ingestion",)


def payload(**updates):
    return dict(
        tag="#P0LYQ2",
        name="Синтетический <игрок> 😀",
        townHallLevel=3,
        builderHallLevel=2,
        troops=[
            {"name": "Baby Dragon", "village": "home", "level": 2, "maxLevel": 12},
            {"name": "Baby Dragon", "village": "builderBase", "level": 8, "maxLevel": 20},
        ],
        heroes=[],
        spells=[],
        **updates,
    )


def encoded(**updates):
    data = payload()
    data.update(updates)
    return json.dumps(data).encode()


class FakeClient:
    def __init__(self):
        self.calls = []
        self.error = None
        self.data = encoded()
        self.pause = None

    async def get_profile(self, tag):
        self.calls.append(tag)
        if self.pause:
            self.pause[0].set()
            await self.pause[1].wait()
        if self.error:
            raise self.error
        return parse_profile(self.data, tag)


@pytest.fixture
def polling(workflow):
    imports, account, clock = workflow
    client = FakeClient()
    return ProfileSync(imports.ownership, client), client, imports, account, clock


async def facts(factory):
    async with factory() as session:
        return await session.scalar(select(func.count()).select_from(VillageProfileFact))


def test_compound_identity_no_invented_pets_or_export_and_global_max_preserved():
    profile = json.loads(parse_profile(encoded(), "#P0LYQ2").payload_json)
    assert len(profile["troops"]) == 2
    assert profile["troops"][0]["village"] != profile["troops"][1]["village"]
    assert "buildings" not in profile and "pets" not in profile
    assert "source_at" not in profile and "builders" not in profile
    assert "heroEquipment" not in profile and profile["heroes"] == []
    assert profile["troops"][0]["maxLevel"] > profile["townHallLevel"]
    reordered = payload()
    reordered["troops"].reverse()
    assert (
        parse_profile(json.dumps(reordered).encode(), "#P0LYQ2").content_hash
        == parse_profile(encoded(), "#P0LYQ2").content_hash
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"tag": "#Q2L0Y"},
        {"tag": False},
        {"name": "\ud800"},
        {"townHallLevel": True},
        {"builderHallLevel": -1},
        {"troops": None},
        {"troops": [None]},
        {"troops": [{"name": "x", "level": 1, "village": "capital"}]},
        {"troops": [{"name": "x", "level": True, "village": "home"}]},
        {"troops": [{"name": "x", "level": 5, "maxLevel": 4, "village": "home"}]},
        {"troops": [{"name": "x", "level": 1, "village": "home"}] * 2},
        {"troops": [{"name": "x", "level": 1, "village": "home"}] * 501},
        {"authorization": "not-a-real-secret"},
    ],
)
def test_profile_contract_rejections(changes):
    with pytest.raises(ClashApiMalformed):
        parse_profile(encoded(**changes), "#P0LYQ2")


@pytest.mark.parametrize(
    "raw",
    [b"[]", b"{", b"\xff", b'{"tag":1,"tag":2}', b'{"number":' + b"9" * 5000 + b"}", b" " * 262145],
)
def test_bounded_json_failures(raw):
    with pytest.raises(ClashApiMalformed):
        parse_profile(raw, "#P0LYQ2")


@pytest.mark.parametrize(
    "status,error",
    [
        (403, ClashApiUnauthorized),
        (401, ClashApiUnauthorized),
        (404, ClashApiNotFound),
        (429, ClashApiUnavailable),
        (503, ClashApiUnavailable),
        (400, ClashApiPermanent),
        (302, ClashApiPermanent),
    ],
)
async def test_http_errors_do_not_sleep_or_retry_or_read_body(status, error):
    requests = []

    def responder(request):
        requests.append(request)
        return httpx.Response(
            status, headers={"Retry-After": "300"}, content=b"private-response-must-not-be-logged"
        )

    client = PlayerProfileClient("synthetic-key", transport=httpx.MockTransport(responder))
    try:
        with pytest.raises(error) as result:
            await client.get_profile("#P0LYQ2")
        assert "private-response" not in str(result.value) and len(requests) == 1
        if status in {429, 503}:
            assert result.value.retry_after == 300
        assert requests[0].url.raw_path == b"/v1/players/%23P0LYQ2"
    finally:
        await client.aclose()


async def test_http_success_transport_error_and_stream_size_limit():
    for response in (
        httpx.Response(200, content=encoded()),
        httpx.Response(200, content=b" " * 262145),
    ):
        client = PlayerProfileClient(
            "synthetic-key",
            transport=httpx.MockTransport(lambda request, response=response: response),
        )
        try:
            if len(response.content) > 262144:
                with pytest.raises(ClashApiMalformed):
                    await client.get_profile("#P0LYQ2")
            else:
                assert (await client.get_profile("#P0LYQ2")).content_hash
        finally:
            await client.aclose()

    def fail(request):
        raise httpx.ConnectError("synthetic-secret-not-for-log")

    client = PlayerProfileClient("synthetic-key", transport=httpx.MockTransport(fail))
    try:
        with pytest.raises(ClashApiUnavailable):
            await client.get_profile("#P0LYQ2")
    finally:
        await client.aclose()


async def test_actual_poll_dedup_no_export_or_military_writes_and_readonly(polling, pg_factory):
    sync, client, imports, account, clock = polling
    await accept(imports, account, sample())
    before = await counts(pg_factory)
    assert await sync.request(ACTOR, account.link_id, account.generation)
    assert not await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    assert len(client.calls) == 1 and await facts(pg_factory) == 1
    clock[0] += timedelta(hours=7)
    await sync.run()
    assert len(client.calls) == 2 and await facts(pg_factory) == 1
    assert await counts(pg_factory) == before
    async with VillageFacade(imports.ownership).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert view.profile_checked_at == clock[0] and view.profile_json is not None
        assert view.hall_level == 3 and view.exact_percent is None
    assert len(client.calls) == 2 and await facts(pg_factory) == 1
    client.data = encoded(townHallLevel=4)
    clock[0] += timedelta(hours=7)
    await sync.run()
    assert await facts(pg_factory) == 2
    async with VillageFacade(imports.ownership).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert view.hall_level == 3 and any("разные ратуши" in warning for warning in view.warnings)
    # A→B→A is three facts, not reuse of the old A capture/confirmation time.
    client.data = encoded()
    clock[0] += timedelta(hours=7)
    await sync.run()
    assert await facts(pg_factory) == 3


async def test_concurrent_workers_shared_budget_make_one_request(polling, pg_factory):
    sync, client, _, account, _clock = polling
    await sync.request(ACTOR, account.link_id, account.generation)
    await asyncio.gather(sync.run(), sync.run(), sync.run())
    assert len(client.calls) == 1 and await facts(pg_factory) == 1


async def test_unlink_during_http_immediate_cancellation_and_no_old_generation_commit(
    polling, pg_factory
):
    sync, client, imports, account, _clock = polling
    client.pause = (asyncio.Event(), asyncio.Event())
    await sync.request(ACTOR, account.link_id, account.generation)
    task = asyncio.create_task(sync.run())
    await asyncio.wait_for(client.pause[0].wait(), 2)
    await asyncio.wait_for(
        imports.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True), 2
    )
    client.pause[1].set()
    await task
    assert await facts(pg_factory) == 0
    async with pg_factory() as session:
        assert (await session.get(VillageProfileJob, account.link_id)).status == "CANCELLED"
    with pytest.raises(PersonalAccessDenied):
        await sync.request(ACTOR, account.link_id, account.generation)


@pytest.mark.parametrize(
    "error,status,code",
    [
        (ClashApiUnauthorized("private"), "PENDING", "UNAUTHORIZED"),
        (ClashApiNotFound("private"), "DEAD", "NOT_FOUND"),
        (ClashApiPermanent("private"), "DEAD", "PERMANENT"),
        (ClashApiMalformed("private"), "PENDING", "MALFORMED"),
        (ClashApiUnavailable("private", retry_after=300), "PENDING", "UNAVAILABLE"),
        (ValueError("private"), "PENDING", "UNEXPECTED"),
    ],
)
async def test_failures_preserve_facts_and_backoff_without_private_logs(
    polling, pg_factory, caplog, error, status, code
):
    sync, client, _, account, clock = polling
    await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    clock[0] += timedelta(minutes=10)
    client.error = error
    await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    assert await facts(pg_factory) == 1 and "private" not in caplog.text
    async with pg_factory() as session:
        job = await session.get(VillageProfileJob, account.link_id)
        assert job.status == status and job.last_error == code and job.next_due > clock[0]
        if code == "UNAUTHORIZED":
            budget = await session.get(VillageProfileBudget, "player")
            assert budget.circuit_until == clock[0] + timedelta(hours=1)
    await sync.run()
    assert len(client.calls) == 2


async def test_lease_expiry_old_claim_cas_and_restart_recovery(polling, pg_factory):
    sync, _client, _, account, clock = polling
    await sync.request(ACTOR, account.link_id, account.generation)
    first = await sync._claim(clock[0])
    clock[0] += timedelta(seconds=31)
    await sync._success(first, parse_profile(encoded(), account.player_tag))
    assert await facts(pg_factory) == 0  # expired response rejected, even without another claim
    await sync._failure(first, "NOT_FOUND")
    async with pg_factory() as session:
        expired = await session.get(VillageProfileJob, account.link_id)
        assert expired.status == "RUNNING" and expired.claim_key == first.key
    clock[0] += timedelta(seconds=30)
    second = await sync._claim(clock[0])
    assert first.key != second.key
    await sync._success(first, parse_profile(encoded(), account.player_tag))
    assert await facts(pg_factory) == 0
    await sync._success(second, parse_profile(encoded(), account.player_tag))
    assert await facts(pg_factory) == 1
    async with pg_factory() as session:
        assert (await session.get(VillageProfileJob, account.link_id)).status == "IDLE"


async def test_low_priority_budget_war_guard_and_automatic_bounded_seed(polling, pg_factory):
    sync, client, _, account, clock = polling
    sync.busy = lambda: True
    await sync.run()
    assert not client.calls
    async with pg_factory() as session:
        job = await session.get(VillageProfileJob, account.link_id)
        assert clock[0] <= job.next_due < clock[0] + timedelta(minutes=5)
    sync.busy = lambda: False
    await sync.request(ACTOR, account.link_id, account.generation)
    async with pg_factory() as session:
        await session.execute(text("SELECT pg_advisory_lock(1930093001)"))
        try:
            await sync.run()
            assert not client.calls
        finally:
            await session.execute(text("SELECT pg_advisory_unlock(1930093001)"))
    await sync.run()
    assert len(client.calls) == 1


async def test_immutable_profile_fact_and_no_cascading_loss_after_unlink(polling, pg_factory):
    sync, _client, imports, account, _ = polling
    await sync.request(ACTOR, account.link_id, account.generation)
    await sync.run()
    with pytest.raises(SQLAlchemyError):
        async with pg_factory() as session, session.begin():
            await session.execute(text("UPDATE village_profile_facts SET payload='{}'"))
    await imports.ownership.unlink(ACTOR, account.link_id, account.generation, confirmed=True)
    assert await facts(pg_factory) == 1
    async with pg_factory() as session:
        assert await session.get(VillageProfileState, account.account_id)


@pytest.mark.parametrize("interval", [True, 899, 86401])
def test_bad_poll_interval(workflow, interval):
    with pytest.raises(ValueError):
        ProfileSync(workflow[0].ownership, FakeClient(), interval_seconds=interval)
