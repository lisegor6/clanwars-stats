from __future__ import annotations

import asyncio
import hashlib
import tarfile
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from test_postgres_integration import (
    FakeBot,
    FakeClanClient,
    FullTrackerClient,
    fixture,
    make_clan,
    make_user,
)

from app.api.clash_client import ClashApiClient
from app.api.exceptions import ClashApiMalformed, ClashApiUnavailable
from app.api.war_validation import final_snapshot_complete, validate_war
from app.models import (
    AdminUser,
    Attack,
    Clan,
    CWLDiscovery,
    CWLSeason,
    OutboxDelivery,
    OutboxMessage,
    WarMember,
)
from app.services.authorization_service import AuthorizationService
from app.services.bot_application_service import BotApplicationService
from app.services.maintenance_service import MaintenanceService
from app.services.outbox_service import OutboxService, OutboxWorker
from app.services.report_service import ReportService
from app.services.tracker import Tracker
from app.services.war_sync_service import WarPayloadSource, WarSyncService


def complete_payload(state: str = "preparation") -> dict:
    payload = fixture("normal_current_war.json")
    payload["teamSize"] = 1
    payload["state"] = state
    return payload


async def test_late_final_snapshot_requires_full_roster_and_cumulative_counters(pg_factory):
    payload = complete_payload("warEnded")
    assert not final_snapshot_complete(payload)
    payload["clan"]["attacks"], payload["opponent"]["attacks"] = 1, 0
    assert final_snapshot_complete(payload)
    async with pg_factory() as session:
        owner = await make_user(session, 96001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war.observed_from == "warEnded" and war.data_completeness == "COMPLETE"
        payload["clan"]["attacks"] = 2
        assert not final_snapshot_complete(payload)


async def test_regressed_snapshots_never_erase_history_or_claim_completeness(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 97001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        sync = WarSyncService(session)
        war = await sync.sync_normal_war(
            clan, complete_payload("inWar"), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await sync.sync_normal_war(
            clan, complete_payload("preparation"), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war.state == "inWar"
        final = complete_payload("warEnded")
        final["clan"]["members"][0]["attacks"] = []
        final["clan"]["attacks"], final["opponent"]["attacks"] = 0, 0
        await sync.sync_normal_war(clan, final, source=WarPayloadSource.NORMAL_CURRENT_WAR)
        assert war.state == "warEnded" and war.data_completeness == "PARTIAL"
        assert (
            await session.scalar(
                select(func.count()).select_from(Attack).where(Attack.war_id == war.id)
            )
            == 1
        )


async def report_job(factory, directory, *, second: bool = False):
    async with factory() as session:
        owner = await make_user(session, 1201)
        clan = await make_clan(session, "#P0LYQ2", owner)
        recipient = owner
        if second:
            recipient = await make_user(session, 1202)
            await AuthorizationService(session).grant_admin(owner, clan, 1202)
        war = await WarSyncService(session).sync_normal_war(
            clan, complete_payload("warEnded"), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        report = await ReportService(session, directory).generate_normal(war, clan)
        job = await OutboxService(session).reserve_report(report, clan, "Statistics")
        await session.flush()
        delivery = OutboxDelivery(
            outbox_message_id=job.id,
            telegram_chat_id=recipient.telegram_user_id,
            recipient_type="ADMIN_DM",
            admin_user_id=recipient.id,
            status="PENDING",
        )
        session.add(delivery)
        await session.commit()
        return owner.id, clan.id, job.id, delivery.id


async def test_sent_report_repair_does_not_resurrect_sent_job(pg_factory, tmp_path):
    _, _, job_id, delivery_id = await report_job(pg_factory, tmp_path)
    worker = OutboxWorker(pg_factory, FakeBot(), tmp_path)
    await worker.deliver_pending()
    async with pg_factory() as session:
        job = await session.get(OutboxMessage, job_id)
        assert job.status == "SENT"
        await MaintenanceService(session, tmp_path).regenerate_normal_report(
            job.excel_report_id, actor_telegram_user_id=1201, dry_run=False, requeue=True
        )
        await session.commit()
        assert job.status == "SENT"
        assert (await session.get(OutboxDelivery, delivery_id)).status == "SENT"


async def test_workbook_checkpoint_roundtrip_preserves_checksum(pg_factory, tmp_path):
    _, _, job_id, _ = await report_job(pg_factory, tmp_path / "reports")
    from pathlib import Path

    async with pg_factory() as session:
        job = await session.get(OutboxMessage, job_id)
        file = Path(job.payload["file_path"])
    checksum = hashlib.sha256(file.read_bytes()).hexdigest()
    archive = tmp_path / "checkpoint.tar"
    with tarfile.open(archive, "w") as bundle:
        bundle.add(file, arcname=file.name)
    restored = tmp_path / "restored"
    with tarfile.open(archive) as bundle:
        bundle.extractall(restored, filter="data")
    assert hashlib.sha256((restored / file.name).read_bytes()).hexdigest() == checksum


async def test_tracker_database_guard_covers_two_instances(pg_factory, tmp_path):
    first = Tracker(pg_factory, FullTrackerClient(complete_payload()), tmp_path, FakeBot())
    second = Tracker(pg_factory, FullTrackerClient(complete_payload()), tmp_path, FakeBot())
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def slow():
        calls.append("first")
        entered.set()
        await release.wait()

    async def other():
        calls.append("second")

    first._sync_pass, second._sync_pass = slow, other
    task = asyncio.create_task(first.sync_all())
    await entered.wait()
    try:
        await second.sync_all()
        assert calls == ["first"]
    finally:
        release.set()
        await task
    await second.sync_all()
    assert calls == ["first", "second"]


async def test_fresh_reminder_delivered_but_superseded_one_expires(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 95001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, complete_payload("inWar"), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        war.end_time = datetime.now(UTC) + timedelta(hours=2)
        payload = {
            "text": "current snapshot",
            "snapshot_at": war.last_snapshot_at.isoformat(),
            "expires_at": (datetime.now(UTC) + timedelta(seconds=120)).isoformat(),
        }
        old = await OutboxService(session).reserve(
            clan.id, "WAR_REMINDER", "old", payload, war_id=war.id
        )
        new = await OutboxService(session).reserve(
            clan.id, "WAR_REMINDER", "new", payload, war_id=war.id
        )
        await session.commit()
        old_id, new_id = old.id, new.id
    bot = FakeBot()
    worker = OutboxWorker(pg_factory, bot, tmp_path)
    await worker.deliver_pending()
    assert bot.messages == [95001]
    async with pg_factory() as session:
        assert (await session.get(OutboxMessage, old_id)).status == "EXPIRED"
        assert (await session.get(OutboxMessage, new_id)).status == "SENT"


async def test_failed_legacy_report_is_actionable(pg_factory, tmp_path):
    _, _, job_id, _ = await report_job(pg_factory, tmp_path)
    async with pg_factory() as session:
        job = await session.get(OutboxMessage, job_id)
        job.status = "FAILED"
        await session.commit()
    bot = FakeBot()
    assert await OutboxWorker(pg_factory, bot, tmp_path).deliver_pending() == 1
    assert bot.documents == [1201]


async def test_revoke_during_file_preparation_prevents_dispatch_and_late_completion(
    pg_factory, tmp_path
):
    owner_id, clan_id, job_id, delivery_id = await report_job(pg_factory, tmp_path, second=True)
    bot = FakeBot()
    worker = OutboxWorker(pg_factory, bot, tmp_path)

    async def revoke(_job_id, _delivery_id=None, **kwargs):
        async with pg_factory() as session:
            owner = await session.get(AdminUser, owner_id)
            clan = await session.get(Clan, clan_id)
            await AuthorizationService(session).revoke_admin(owner, clan, 1202)
            await session.commit()
        return True

    worker._ensure_report_file = revoke
    await worker._deliver_recipient(job_id, delivery_id)
    await worker._mark_delivery(delivery_id, "SENT", None, None, sent=True, claim_token="obsolete")
    assert bot.documents == []
    async with pg_factory() as session:
        assert (await session.get(OutboxDelivery, delivery_id)).status == "CANCELLED"


async def test_duplicate_workers_do_not_duplicate_recipient_dispatch(pg_factory, tmp_path):
    _, _, job_id, delivery_id = await report_job(pg_factory, tmp_path)
    bot = FakeBot()
    worker = OutboxWorker(pg_factory, bot, tmp_path)
    await asyncio.gather(
        worker._deliver_recipient(job_id, delivery_id),
        worker._deliver_recipient(job_id, delivery_id),
    )
    assert bot.documents == [1201]


async def test_two_explicit_wars_same_opponent_remain_separate(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 1301)
        clan = await make_clan(session, "#P0LYQ2", owner)
        service = WarSyncService(session)
        old = await service.sync_normal_war(
            clan, complete_payload(), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await session.flush()
        changed = complete_payload()
        changed.update(
            preparationStartTime="20261002T120000.000Z",
            startTime="20261003T120000.000Z",
            endTime="20261004T120000.000Z",
        )
        changed["clan"]["members"][0]["name"] = "New history"
        new = await service.sync_normal_war(
            clan, changed, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert old.id != new.id
        assert old.abandoned_at and old.data_completeness == "PARTIAL"
        await session.flush()
        assert await session.scalar(select(func.count()).select_from(Attack)) == 2
        names = (
            await session.scalars(select(WarMember.player_name).order_by(WarMember.war_id))
        ).all()
        assert names == ["Sanitized Player", "New history"]


async def test_missing_times_are_filled_without_changing_identity(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 1302)
        clan = await make_clan(session, "#P0LYQ2", owner)
        payload = complete_payload()
        del payload["startTime"]
        service = WarSyncService(session)
        old = await service.sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        identity = old.external_war_id
        new = await service.sync_normal_war(
            clan, complete_payload(), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert new.id == old.id and new.start_time and new.external_war_id == identity


@pytest.mark.parametrize("failure", ["ended", "deadline", "abandoned", "window", "snapshot"])
async def test_expired_queued_reminders_are_never_sent(pg_factory, tmp_path, failure):
    async with pg_factory() as session:
        owner = await make_user(session, 1501)
        clan = await make_clan(session, "#P0LYQ2", owner)
        payload = complete_payload("inWar")
        payload.update(
            preparationStartTime=(datetime.now(UTC) - timedelta(days=1)).strftime(
                "%Y%m%dT%H%M%S.000Z"
            ),
            startTime=(datetime.now(UTC) - timedelta(hours=1)).strftime("%Y%m%dT%H%M%S.000Z"),
            endTime=(datetime.now(UTC) + timedelta(hours=6)).strftime("%Y%m%dT%H%M%S.000Z"),
        )
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await session.flush()
        metadata = {
            "text": "6h left",
            "notification_type": "6h",
            "snapshot_at": war.last_snapshot_at.isoformat(),
            "expires_at": (datetime.now(UTC) + timedelta(seconds=120)).isoformat(),
        }
        if failure == "ended":
            war.state = "warEnded"
        if failure == "deadline":
            war.end_time = datetime.now(UTC) - timedelta(seconds=1)
        if failure == "abandoned":
            war.abandoned_at = datetime.now(UTC)
        if failure == "window":
            metadata["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        if failure == "snapshot":
            war.last_snapshot_at += timedelta(seconds=1)
        job = await OutboxService(session).reserve(
            clan.id, "WAR_REMINDER", "expire:" + failure, metadata, war_id=war.id
        )
        await session.commit()
        job_id = job.id
    bot = FakeBot()
    await OutboxWorker(pg_factory, bot, tmp_path).deliver_pending()
    assert bot.messages == []
    async with pg_factory() as session:
        assert (await session.get(OutboxMessage, job_id)).status == "EXPIRED"


async def test_normal_error_cannot_be_hidden_by_cwl_success(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 1401)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await session.commit()
        clan_id = clan.id
    tracker = Tracker(pg_factory, FullTrackerClient(complete_payload()), tmp_path, FakeBot())
    await tracker._record_success(clan_id, "last_normal_success_at")
    await tracker._record_error(
        clan_id, "ClashApiUnavailable", "normal unavailable", endpoint="normal"
    )
    await tracker._record_success(clan_id, "last_cwl_success_at")
    screen = await BotApplicationService(pg_factory, FakeClanClient(), set()).status_screen(1401)
    assert "Clash API: DEGRADED" in screen
    await tracker._record_success(clan_id, "last_normal_success_at")
    assert "Clash API: OK" in await BotApplicationService(
        pg_factory, FakeClanClient(), set()
    ).status_screen(1401)


async def test_group_state_changes_even_when_every_discovery_is_terminal(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 1701)
        clan = await make_clan(session, "#P0LYQ2", owner)
        session.add(
            CWLDiscovery(
                clan_id=clan.id, season="2026-09", war_tag="#8YVQ", round_index=1, status="FOREIGN"
            )
        )
        await session.commit()
        clan_id = clan.id

    class NeverFetch:
        async def get_cwl_war(self, _tag):
            raise AssertionError("Terminal discovery fetched")

    tracker = Tracker(pg_factory, NeverFetch(), tmp_path, FakeBot())
    group = {"season": "2026-09", "state": "inWar", "rounds": [{"warTags": ["#8YVQ"]}]}
    await tracker._persist_cwl(clan_id, group)
    await tracker._persist_cwl(clan_id, dict(group, state="ended"))
    async with pg_factory() as session:
        season = await session.scalar(select(CWLSeason))
        assert season.state == "ended" and season.last_group_success_at


async def test_malformed_cwl_is_retryable_not_foreign(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 1801)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await session.commit()
        clan_id = clan.id

    class Malformed:
        async def get_cwl_war(self, _tag):
            return {"state": "inWar"}

    await Tracker(pg_factory, Malformed(), tmp_path, FakeBot())._persist_cwl(
        clan_id, {"season": "2026-09", "state": "inWar", "rounds": [{"warTags": ["#8YVQ"]}]}
    )
    async with pg_factory() as session:
        row = await session.scalar(select(CWLDiscovery))
        assert row.status == "FAILED_RETRYABLE" and row.last_error == "ClashApiMalformed"


def test_roster_completeness_is_separate_from_first_lifecycle_state():
    assert not validate_war(fixture("normal_current_war.json"))
    assert validate_war(complete_payload())
    invalid = complete_payload()
    invalid["clan"]["members"][0]["attacks"][0]["stars"] = 4
    with pytest.raises(ClashApiMalformed):
        validate_war(invalid)


async def test_server_retry_after_120_defers_without_early_second_request():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(429, headers={"Retry-After": "120"})

    client = ClashApiClient(
        "placeholder", "https://example.invalid", transport=httpx.MockTransport(handle)
    )
    try:
        with pytest.raises(ClashApiUnavailable) as error:
            await client.get_current_war("#P0LYQ2")
        assert error.value.retry_after == 120 and len(requests) == 1
    finally:
        await client.aclose()
