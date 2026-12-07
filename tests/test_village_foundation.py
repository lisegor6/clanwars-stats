"""Synthetic, anonymized contract shapes; never real tags/tokens/exports."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.models import AdminUser, ClanAdmin, OutboxMessage, Player, Recommendation
from app.village import ownership as ownership_module
from app.village.export import InvalidVillageExport, parse_export
from app.village.models import VillageAccount, VillageLink, VillageUser, VillageVerificationFlow
from app.village.ownership import OwnershipService
from app.village.security import OwnedAccount, PersonalAccessDenied, PersonalCallbacks, PrivateActor
from app.village.verification import PlayerTokenVerifier, VerificationUnavailable

NOW = datetime(2026, 10, 1, 12, tzinfo=UTC)
ACTOR = PrivateActor(701, 701, True)
OTHER = PrivateActor(702, 702, True)
OWNED = OwnedAccount(1, 1, "#P0LYQ2", "a" * 32)


def sample(**updates):
    # Derived schema shape only, with invented tag/counts/levels and fixed time.
    payload = {
        "tag": "#P0LYQ2",
        "timestamp": int(NOW.timestamp()),
        "buildings": [
            {"data": 1000001, "lvl": 3},
            {"data": 1000010, "lvl": 2, "cnt": 3},
            {"data": 1000008, "lvl": 1, "timer": 600},
        ],
        "heroes": [{"data": 28000000, "lvl": 2, "timer": 30}],
        "pets": [],
        "buildings2": [{"data": 1000034, "lvl": 2}],
        "units2": [],
        "helpers": [{"data": 93000000, "lvl": 1, "helper_cooldown": 120}],
        "boosts": {"clocktower_cooldown": 60},
    }
    payload.update(updates)
    return payload


def parsed(payload):
    return parse_export(json.dumps(payload), received_at=NOW, selected_tag="#P0LYQ2")


@pytest.mark.parametrize(
    "changes",
    [
        {"user_id": 0},
        {"user_id": True},
        {"chat_id": 999},
        {"private": False},
        {"bot": True},
        {"forwarded": True},
        {"user_id": 2**63},
    ],
)
def test_private_actor_rejects(changes):
    with pytest.raises(PersonalAccessDenied):
        dataclasses.replace(ACTOR, **changes).require()


def test_signed_callback_bound_to_actor_generation_scope_and_deadline():
    callbacks = PersonalCallbacks(b"k" * 32)
    value = callbacks.issue(ACTOR, OWNED, "h", "view", 1000)
    assert len(value.encode()) <= 64
    assert callbacks.check(ACTOR, OWNED, value, 1000) == ("h", "view")
    for actor, account, data, now in (
        (OTHER, OWNED, value, 1000),
        (ACTOR, dataclasses.replace(OWNED, generation="b" * 32), value, 1000),
        (ACTOR, dataclasses.replace(OWNED, account_id=2), value, 1000),
        (ACTOR, OWNED, value.replace(":h:", ":b:"), 1000),
        (ACTOR, OWNED, value, 1600),
        (ACTOR, OWNED, value, 999),
        (ACTOR, OWNED, "bad", 1000),
        (ACTOR, OWNED, "x" * 65, 1000),
    ):
        with pytest.raises(PersonalAccessDenied):
            callbacks.check(actor, account, data, now)
    with pytest.raises(ValueError):
        PersonalCallbacks(b"small")
    for village, action, now in (
        ("capital", "view", 1000),
        ("h", "grant", 1000),
        ("h", "view", -1),
    ):
        with pytest.raises(ValueError):
            callbacks.issue(ACTOR, OWNED, village, action, now)
    with pytest.raises(ValueError):
        callbacks.issue(ACTOR, dataclasses.replace(OWNED, link_id=10**60), "h", "view", 1000)


def test_export_preserves_actual_fields_without_claiming_full_or_completed_timer():
    result = parsed(sample())
    assert result.identity_confirmed
    assert result.source_at == NOW and result.received_at == NOW
    assert "buildings2" in result.present_sections and "traps2" not in result.present_sections
    assert "pets" in result.present_sections  # empty known section != absent section
    assert sum(r.count for r in result.records if r.data_id == 1000010) == 3
    hero = next(r for r in result.records if r.section == "heroes")
    assert hero.timer == 30 and hero.level == 2  # raw level, NOT a completed-history claim
    assert "clocktower_cooldown" in result.extra_json
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.player_tag = "oops"


def test_reorder_split_counts_cosmetics_timestamp_dont_duplicate_content():
    first = sample()
    second = sample(timestamp=int(NOW.timestamp()) - 60, skins=[123])
    second["buildings"] = list(reversed(second["buildings"]))
    second["buildings"] = [r for r in second["buildings"] if r["data"] != 1000010]
    second["buildings"].extend(
        [{"data": 1000010, "lvl": 2, "cnt": 1}, {"data": 1000010, "lvl": 2, "cnt": 2}]
    )
    assert parsed(first).content_hash == parsed(second).content_hash


def test_unknown_ids_and_modules_not_dropped_or_interpreted_as_zero():
    result = parsed(
        sample(
            buildings=[
                {"data": 123456789, "types": [{"data": 123, "modules": [{"data": 456, "lvl": 1}]}]}
            ]
        )
    )
    record = next(r for r in result.records if r.section == "buildings")
    assert record.level is None and record.data_id == 123456789
    assert "modules" in record.details_json


@pytest.mark.parametrize(
    "updates",
    [
        {"tag": "#Q2L0Y"},
        {"tag": 123},
        {"tag": "bad!"},
        {"buildings": None},
        {"buildings": [None]},
        {"buildings": [{}]},
        {"buildings": [{"data": True, "lvl": 1}]},
        {"buildings": [{"data": 1, "lvl": -1}]},
        {"buildings": [{"data": 1, "lvl": 1, "cnt": 0}]},
        {"buildings": [{"data": 1, "lvl": 1, "cnt": 2, "timer": 30}]},
        {"buildings": [{"data": 1, "cnt": 10000}, {"data": 2, "cnt": 10000}]},
        {"timestamp": int(NOW.timestamp()) + 301},
        {"timestamp": -1},
        {"password": "not-a-secret"},
        {"unknown": 1.5},
        {"unknown": "x" * 2049},
    ],
)
def test_export_rejects_invalid_limits(updates):
    with pytest.raises(InvalidVillageExport):
        parsed(sample(**updates))


@pytest.mark.parametrize(
    "raw", [b"\xff", "[]", "{}", '{"units":[],"units":[]}', "{", "x" * 1048577]
)
def test_export_rejects_bad_encoding_json_duplicates_size(raw):
    with pytest.raises(InvalidVillageExport):
        parse_export(raw, received_at=NOW, selected_tag="#P0LYQ2")


def test_export_depth_nodes_missing_identity_time():
    deep = {}
    for _ in range(20):
        deep = {"a": deep}
    with pytest.raises(InvalidVillageExport):
        parsed(sample(unknown=deep))
    with pytest.raises(InvalidVillageExport):
        parsed(sample(unknown=[0] * 12001))
    result = parsed({"units": []})
    assert result.player_tag is None and result.source_at is None and not result.identity_confirmed
    with pytest.raises(ValueError):
        parse_export('{"units":[]}', received_at=NOW.replace(tzinfo=None), selected_tag="#P0LYQ2")


@pytest.mark.parametrize(
    "status,payload,expected",
    [
        (200, {"status": "ok"}, True),
        (200, {"status": "invalid"}, False),
        (200, {"status": True}, None),
        (200, {"status": "OK"}, None),
        (200, {}, None),
        (200, [], None),
        (403, {"status": "ok"}, None),
        (429, {"status": "ok"}, None),
        (503, {"status": "ok"}, None),
        (302, {"status": "ok"}, None),
    ],
)
async def test_verification_requires_exact_positive_result_never_retries(
    caplog, status, payload, expected
):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status, json=payload)

    verifier = PlayerTokenVerifier("synthetic-api-key", transport=httpx.MockTransport(respond))
    try:
        if expected is None:
            with pytest.raises(VerificationUnavailable):
                await verifier.verify("#P0LYQ2", "synthetic-verification")
        else:
            assert await verifier.verify("#P0LYQ2", "synthetic-verification") is expected
        assert len(calls) == 1 and calls[0].method == "POST"
        assert calls[0].url.raw_path == b"/v1/players/%23P0LYQ2/verifytoken"
        assert json.loads(calls[0].content) == {"token": "synthetic-verification"}
        assert "synthetic-verification" not in caplog.text
    finally:
        await verifier.aclose()


async def test_verification_network_malformed_and_bad_input_safe():
    def timeout(request):
        raise httpx.ReadTimeout("synthetic-verification", request=request)

    for transport in (
        httpx.MockTransport(timeout),
        httpx.MockTransport(lambda request: httpx.Response(200, content=b"bad")),
    ):
        verifier = PlayerTokenVerifier("synthetic-api-key", transport=transport)
        try:
            with pytest.raises(VerificationUnavailable) as error:
                await verifier.verify("#P0LYQ2", "synthetic-verification")
            assert "synthetic-verification" not in str(error.value)
            for token in ("", "bad token", "x" * 257, "кириллица"):
                with pytest.raises(VerificationUnavailable):
                    await verifier.verify("#P0LYQ2", token)
        finally:
            await verifier.aclose()


class FakeVerifier:
    def __init__(self, result=True):
        self.result = result
        self.calls = 0

    async def verify(self, tag, token):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.integration
async def test_link_multiclient_conflict_readonly_no_military_writes_and_relink(pg_factory):
    verifier = FakeVerifier()
    service = OwnershipService(pg_factory, verifier, clock=lambda: NOW)
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    link = await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    assert await service.verify_and_link(ACTOR, nonce, "synthetic-verification") == link
    nonce = await service.begin(OTHER, "#P0LYQ2")
    with pytest.raises(PersonalAccessDenied):
        await service.verify_and_link(OTHER, nonce, "synthetic-verification")
    async with service.disclosure(ACTOR, link.link_id, link.generation) as item:
        assert item == link
    for actor, generation in ((OTHER, link.generation), (ACTOR, "stale")):
        with pytest.raises(PersonalAccessDenied):
            async with service.disclosure(actor, link.link_id, generation):
                pytest.fail("unauthorized disclosure")
    with pytest.raises(PersonalAccessDenied):
        await service.unlink(ACTOR, link.link_id, link.generation, confirmed=False)
    await service.unlink(ACTOR, link.link_id, link.generation, confirmed=True)
    assert await service.accounts(ACTOR) == ()
    with pytest.raises(PersonalAccessDenied):
        async with service.disclosure(ACTOR, link.link_id, link.generation):
            pytest.fail("revoked disclosure")
    nonce = await service.begin(OTHER, "#P0LYQ2")
    newer = await service.verify_and_link(OTHER, nonce, "synthetic-verification")
    assert newer.account_id == link.account_id and newer.generation != link.generation
    async with pg_factory() as session:
        for model in (AdminUser, ClanAdmin, Player, OutboxMessage, Recommendation):
            assert await session.scalar(select(func.count()).select_from(model)) == 0
        assert await session.scalar(select(func.count()).select_from(VillageAccount)) == 1
        assert await session.scalar(select(func.count()).select_from(VillageLink)) == 2
        stored = (
            (
                await session.execute(
                    text("SELECT to_jsonb(f)::text FROM village_verification_flows f")
                )
            )
            .scalars()
            .all()
        )
        assert "synthetic-verification" not in str(stored)


@pytest.mark.integration
@pytest.mark.parametrize("result", [False, "ok", VerificationUnavailable("Temporary")])
async def test_negative_network_or_nonboolean_proof_never_grants_ownership(pg_factory, result):
    service = OwnershipService(pg_factory, FakeVerifier(result), clock=lambda: NOW)
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    with pytest.raises((PersonalAccessDenied, VerificationUnavailable)):
        await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    assert await service.accounts(ACTOR) == ()


@pytest.mark.integration
async def test_expiry_cancel_replacement_and_rate_persist_across_instances(pg_factory):
    time = [NOW]
    verifier = FakeVerifier(False)
    service = OwnershipService(pg_factory, verifier, clock=lambda: time[0])
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    time[0] += timedelta(minutes=5)
    with pytest.raises(PersonalAccessDenied):
        await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    assert verifier.calls == 0
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    await service.cancel(ACTOR)
    with pytest.raises(PersonalAccessDenied):
        await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    for _ in range(5):
        nonce = await service.begin(ACTOR, "#P0LYQ2")
        with pytest.raises(PersonalAccessDenied):
            await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    restarted = OwnershipService(pg_factory, verifier, clock=lambda: time[0])
    nonce = await restarted.begin(OTHER, "#P0LYQ2")
    with pytest.raises(PersonalAccessDenied, match="Слишком много"):
        await restarted.verify_and_link(OTHER, nonce, "synthetic-verification")
    assert verifier.calls == 5
    time[0] += timedelta(minutes=11)
    nonce = await restarted.begin(OTHER, "#P0LYQ2")
    with pytest.raises(PersonalAccessDenied, match="не подтверждена"):
        await restarted.verify_and_link(OTHER, nonce, "synthetic-verification")
    assert verifier.calls == 6


@pytest.mark.integration
async def test_two_owners_race_and_database_unique_even_without_service(pg_factory):
    service = OwnershipService(pg_factory, FakeVerifier(), clock=lambda: NOW)
    nonce1 = await service.begin(ACTOR, "#P0LYQ2")
    nonce2 = await service.begin(OTHER, "#P0LYQ2")
    results = await asyncio.gather(
        service.verify_and_link(ACTOR, nonce1, "synthetic-verification"),
        service.verify_and_link(OTHER, nonce2, "synthetic-verification"),
        return_exceptions=True,
    )
    links = [r for r in results if isinstance(r, OwnedAccount)]
    assert len(links) == 1 and sum(isinstance(r, PersonalAccessDenied) for r in results) == 1
    async with pg_factory() as session, session.begin():
        session.add(
            VillageLink(
                account_id=links[0].account_id,
                telegram_user_id=ACTOR.user_id,
                generation="b" * 32,
                linked_at=NOW,
                preferences={},
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()


@pytest.mark.integration
async def test_cancel_during_network_and_no_concurrent_token_reuse(pg_factory):
    entered, resume = asyncio.Event(), asyncio.Event()

    class WaitingVerifier:
        async def verify(self, tag, token):
            entered.set()
            await resume.wait()
            return True

    service = OwnershipService(pg_factory, WaitingVerifier(), clock=lambda: NOW)
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    task = asyncio.create_task(service.verify_and_link(ACTOR, nonce, "synthetic-verification"))
    await asyncio.wait_for(entered.wait(), 5)
    with pytest.raises(PersonalAccessDenied):
        await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    await service.cancel(ACTOR)
    resume.set()
    with pytest.raises(PersonalAccessDenied):
        await task
    assert await service.accounts(ACTOR) == ()


@pytest.mark.integration
async def test_multiple_accounts_private_reads_and_archived_preferences(pg_factory):
    service = OwnershipService(pg_factory, FakeVerifier(), clock=lambda: NOW)
    for tag in ("#P0LYQ2", "#Q2L0Y"):
        nonce = await service.begin(ACTOR, tag)
        await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    assert len(await service.accounts(ACTOR)) == 2
    with pytest.raises(PersonalAccessDenied):
        await service.accounts(dataclasses.replace(ACTOR, private=False))
    link = (await service.accounts(ACTOR))[0]
    async with pg_factory() as session, session.begin():
        row = await session.get(VillageLink, link.link_id)
        row.preferences = {"timezone": "Europe/Minsk", "builders": 3}
    await service.unlink(ACTOR, link.link_id, link.generation, confirmed=True)
    nonce = await service.begin(OTHER, link.player_tag)
    new = await service.verify_and_link(OTHER, nonce, "synthetic-verification")
    async with pg_factory() as session:
        assert (await session.get(VillageLink, new.link_id)).preferences == {}
        assert (await session.get(VillageLink, link.link_id)).preferences["builders"] == 3
        assert await session.scalar(select(func.count()).select_from(VillageUser)) == 2
        assert (await session.get(VillageVerificationFlow, OTHER.user_id)).status == "DONE"


@pytest.mark.integration
async def test_unlink_gate_serializes_disclosure_and_no_stale_output(pg_factory, monkeypatch):
    service = OwnershipService(pg_factory, FakeVerifier(), clock=lambda: NOW)
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    link = await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    original_lock = ownership_module.lock_scope
    waiting = asyncio.Event()
    unlink_task = None

    async def observed_lock(session, scope):
        if asyncio.current_task() is unlink_task and scope == f"account:{link.account_id}":
            waiting.set()
        await original_lock(session, scope)

    monkeypatch.setattr(ownership_module, "lock_scope", observed_lock)
    async with service.disclosure(ACTOR, link.link_id, link.generation):
        unlink_task = asyncio.create_task(
            service.unlink(ACTOR, link.link_id, link.generation, confirmed=True)
        )
        await asyncio.wait_for(waiting.wait(), 5)
        assert not unlink_task.done()
    await asyncio.wait_for(unlink_task, 5)
    with pytest.raises(PersonalAccessDenied):
        async with service.disclosure(ACTOR, link.link_id, link.generation):
            pytest.fail("stale output after committed unlink")
    for unknown_link, generation in ((999999, link.generation), (link.link_id, "wrong")):
        with pytest.raises(PersonalAccessDenied):
            await service.unlink(ACTOR, unknown_link, generation, confirmed=True)


@pytest.mark.integration
async def test_disclosure_views_do_not_change_personal_rows_or_call_api(pg_factory):
    verifier = FakeVerifier()
    service = OwnershipService(pg_factory, verifier, clock=lambda: NOW)
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    link = await service.verify_and_link(ACTOR, nonce, "synthetic-verification")

    async def snapshot():
        rows = {}
        async with pg_factory() as session:
            for table in (
                "village_users",
                "village_accounts",
                "village_links",
                "village_verification_flows",
                "village_verification_limits",
            ):
                rows[table] = tuple(
                    (
                        await session.execute(
                            text(
                                f"SELECT to_jsonb(t)::text FROM {table} t ORDER BY to_jsonb(t)::text"
                            )
                        )
                    ).scalars()
                )
        return rows

    before = await snapshot()
    calls = verifier.calls
    for _ in range(3):
        assert await service.accounts(ACTOR) == (link,)
        async with service.disclosure(ACTOR, link.link_id, link.generation) as result:
            assert result == link
    assert before == await snapshot()
    assert verifier.calls == calls


@pytest.mark.integration
async def test_pending_verify_invalidated_by_unlink_replacement_and_elapsed_network(pg_factory):
    time = [NOW]
    service = OwnershipService(pg_factory, FakeVerifier(), clock=lambda: time[0])
    nonce = await service.begin(ACTOR, "#P0LYQ2")
    link = await service.verify_and_link(ACTOR, nonce, "synthetic-verification")
    entered, resume = asyncio.Event(), asyncio.Event()

    class WaitingVerifier:
        async def verify(self, tag, token):
            entered.set()
            await resume.wait()
            return True

    service.verifier = WaitingVerifier()
    nonce = await service.begin(ACTOR, "#Q2L0Y")
    task = asyncio.create_task(service.verify_and_link(ACTOR, nonce, "synthetic-verification"))
    await asyncio.wait_for(entered.wait(), 5)
    await service.unlink(ACTOR, link.link_id, link.generation, confirmed=True)
    resume.set()
    with pytest.raises(PersonalAccessDenied):
        await task
    assert await service.accounts(ACTOR) == ()
    entered.clear()
    resume.clear()
    nonce = await service.begin(ACTOR, "#Q2L0Y")
    task = asyncio.create_task(service.verify_and_link(ACTOR, nonce, "synthetic-verification"))
    await asyncio.wait_for(entered.wait(), 5)
    await service.begin(ACTOR, "#P0LYQ2")  # replacement flow invalidates in-flight proof
    resume.set()
    with pytest.raises(PersonalAccessDenied):
        await task
    entered.clear()
    resume.clear()
    nonce = await service.begin(ACTOR, "#Q2L0Y")
    task = asyncio.create_task(service.verify_and_link(ACTOR, nonce, "synthetic-verification"))
    await asyncio.wait_for(entered.wait(), 5)
    time[0] += timedelta(minutes=5)
    resume.set()
    with pytest.raises(PersonalAccessDenied):
        await task
    assert await service.accounts(ACTOR) == ()
