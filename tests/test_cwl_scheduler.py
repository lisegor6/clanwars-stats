"""Persisted CWL recovery exercised through the scheduled sync_all entrypoint."""

import asyncio
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select
from test_postgres_integration import FakeBot, fixture, make_clan, make_user
from test_release_regressions import report_job

from app.api.exceptions import ClashApiMalformed, ClashApiNotFound, ClashApiUnavailable
from app.models import (
    Clan,
    CWLDiscovery,
    CWLExcelReport,
    CWLSeason,
    CWLWar,
    OutboxDelivery,
    OutboxMessage,
    PlayerWarStatistic,
    Recommendation,
)
from app.services.cwl_service import CWLService
from app.services.outbox_service import OutboxService, OutboxWorker
from app.services.report_service import ReportService
from app.services.tracker import Tracker


def group(season="2026-10", state="preparation"):
    return {"season": season, "state": state, "rounds": [], "clans": []}


def final_war():
    payload = fixture("cwl_war.json")
    payload["teamSize"] = 1
    return payload


class Client:
    def __init__(self, group_result=None, war_result=None):
        self.group_result = group_result if group_result is not None else group()
        self.war_result = war_result if war_result is not None else final_war()
        self.group_calls = []
        self.war_calls = []
        self.normal_calls = []

    async def get_current_war(self, tag):
        self.normal_calls.append(tag)
        return {"state": "notInWar"}

    async def get_members(self, tag):
        return {"items": []}

    async def get_league_group(self, tag):
        self.group_calls.append(tag)
        if isinstance(self.group_result, Exception):
            raise self.group_result
        return deepcopy(self.group_result)

    async def get_cwl_war(self, tag):
        self.war_calls.append(tag)
        if isinstance(self.war_result, Exception):
            raise self.war_result
        return deepcopy(self.war_result)


async def seed(
    factory, *, clan_id=None, season="2026-09", tag="#2PQL", status="OWN_RECONCILING", **changes
):
    async with factory() as session:
        if clan_id is None:
            owner = await make_user(session, 88001)
            clan = await make_clan(session, "#P0LYQ2", owner)
            clan_id = clan.id
        row = CWLDiscovery(
            clan_id=clan_id,
            season=season,
            war_tag=tag,
            round_index=1,
            status=status,
            next_attempt_at=datetime.now(UTC) - timedelta(minutes=10),
            reconciliation_deadline=datetime.now(UTC) + timedelta(hours=1),
        )
        for key, value in changes.items():
            setattr(row, key, value)
        session.add(row)
        await session.commit()
        return clan_id, row.id


@pytest.mark.parametrize(
    "failure",
    [
        ClashApiNotFound("group404"),
        ClashApiUnavailable("group500"),
        TimeoutError("group timeout"),
        {"state": "malformed"},
        ClashApiMalformed("invalid JSON"),
    ],
)
async def test_group_failure_does_not_suspend_known_war(pg_factory, tmp_path, failure):
    clan_id, job_id = await seed(pg_factory)
    client = Client(failure)
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert client.war_calls == ["#2PQL"]
    assert client.normal_calls == ["#P0LYQ2"]
    async with pg_factory() as session:
        job = await session.get(CWLDiscovery, job_id)
        war = await session.scalar(select(CWLWar))
        season = await session.get(CWLSeason, war.cwl_season_id)
        assert job.status == "OWN_COMPLETE"
        assert season.season == "2026-09" and season.state == "unknown"
        assert season.last_group_success_at is None and season.group_snapshot is None
        assert war.clan_id == clan_id


@pytest.mark.parametrize("exhaustion", ["deadline", "attempts"])
async def test_expiry_all_seasons_ignores_group_and_war_cooldowns(pg_factory, tmp_path, exhaustion):
    changes = {"next_attempt_at": datetime.now(UTC) + timedelta(days=2)}
    changes.update(
        {"reconciliation_deadline": datetime.now(UTC) - timedelta(seconds=1)}
        if exhaustion == "deadline"
        else {"reconciliation_attempts": 24, "reconciliation_deadline": None}
    )
    clan_id, job_id = await seed(pg_factory, **changes)
    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        clan.endpoint_health = {
            "cwl": {"next_attempt_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
        }
        await session.commit()
    client = Client()
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert client.group_calls == client.war_calls == []
    async with pg_factory() as session:
        job = await session.get(CWLDiscovery, job_id)
        assert job.status == "OWN_FINAL_PARTIAL" and job.next_attempt_at is None
        assert "exhausted" in job.last_error


async def test_new_season_refines_old_report_preserving_observed_group_and_sent(
    pg_factory, tmp_path
):
    _, clan_id, normal_job_id, delivery_id = await report_job(pg_factory, tmp_path)
    bot = FakeBot()
    await OutboxWorker(pg_factory, bot, tmp_path).deliver_pending()
    _, discovery_id = await seed(pg_factory, clan_id=clan_id)
    observed_at = datetime.now(UTC) - timedelta(hours=3)
    async with pg_factory() as session:
        sent = await session.get(OutboxDelivery, delivery_id)
        historical_payload = deepcopy(sent.report_payload)
        clan = await session.get(Clan, clan_id)
        partial = final_war()
        partial["clan"]["members"] = []
        war = await CWLService(session).sync_war(
            clan, "2026-09", 1, "#2PQL", partial, group_state="ended"
        )
        old_season = await session.get(CWLSeason, war.cwl_season_id)
        old_season.group_snapshot = group("2026-09", "ended")
        old_season.last_group_success_at = observed_at
        report = await ReportService(session, tmp_path).generate_cwl(war, clan)
        old_revision, old_path = report.source_revision, report.file_path
        await session.commit()
        old_season_id = old_season.id
    client = Client()
    tracker = Tracker(pg_factory, client, tmp_path, bot)
    await tracker.sync_all()
    await tracker.deliver_outbox()
    async with pg_factory() as session:
        old_season = await session.get(CWLSeason, old_season_id)
        assert old_season.state == "ended" and old_season.last_group_success_at == observed_at
        assert old_season.group_snapshot == group("2026-09", "ended")
        new_season = await session.scalar(select(CWLSeason).where(CWLSeason.season == "2026-10"))
        assert new_season.state == "preparation" and new_season.last_group_success_at
        war = await session.scalar(select(CWLWar))
        report = await session.scalar(select(CWLExcelReport))
        assert war.cwl_season_id == old_season_id
        assert report.source_revision != old_revision and report.file_path != old_path
        assert load_workbook(report.file_path).active["D2"].value == 100
        assert (await session.get(CWLDiscovery, discovery_id)).status == "OWN_COMPLETE"
        assert (await session.get(OutboxMessage, normal_job_id)).status == "SENT"
        sent = await session.get(OutboxDelivery, delivery_id)
        assert sent.status == "SENT" and sent.report_payload == historical_payload
        assert await session.scalar(select(func.count()).select_from(OutboxMessage)) == 1
    assert len(bot.documents) == 1


@pytest.mark.parametrize("group_cooldown", [False, True])
async def test_war_cooldown_survives_group_failure_or_group_cooldown(
    pg_factory, tmp_path, group_cooldown
):
    clan_id, job_id = await seed(pg_factory, next_attempt_at=datetime.now(UTC) + timedelta(hours=1))
    if group_cooldown:
        async with pg_factory() as session:
            clan = await session.get(Clan, clan_id)
            clan.endpoint_health = {
                "cwl": {"next_attempt_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
            }
            await session.commit()
    client = Client(ClashApiNotFound("group404"))
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert client.war_calls == []
    assert len(client.group_calls) == int(not group_cooldown)
    async with pg_factory() as session:
        assert (await session.get(CWLDiscovery, job_id)).reconciliation_attempts == 0


@pytest.mark.parametrize(
    "failure", [ClashApiNotFound("war404"), ClashApiUnavailable("429", retry_after=3600)]
)
async def test_war_error_backoff_restart_and_deadline(pg_factory, tmp_path, failure):
    _, job_id = await seed(pg_factory)
    client = Client(ClashApiNotFound("group404"), failure)
    before = datetime.now(UTC)
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    async with pg_factory() as session:
        job = await session.get(CWLDiscovery, job_id)
        assert job.status == "FAILED_RETRYABLE" and job.reconciliation_attempts == 1
        assert job.next_attempt_at >= before + timedelta(seconds=getattr(failure, "retry_after", 2))
        assert job.last_error == type(failure).__name__ and job.error_history
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert client.war_calls == ["#2PQL"]
    async with pg_factory() as session:
        job = await session.get(CWLDiscovery, job_id)
        job.reconciliation_deadline = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert client.war_calls == ["#2PQL"]
    async with pg_factory() as session:
        assert (await session.get(CWLDiscovery, job_id)).status == "OWN_FINAL_PARTIAL"


async def test_terminal_and_placeholder_tags_never_fetched(pg_factory, tmp_path):
    clan_id, _ = await seed(pg_factory, status="OWN_COMPLETE")
    for index, state in enumerate(["FOREIGN", "OWN_FINAL_PARTIAL", "PLACEHOLDER"]):
        await seed(pg_factory, clan_id=clan_id, status=state, tag=f"#TAG{index}")
    await seed(pg_factory, clan_id=clan_id, status="OWN_PENDING", tag="#0")
    await seed(pg_factory, clan_id=clan_id, status="OWN_PENDING", tag="PLACEHOLDER:1")
    client = Client()
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert client.war_calls == []


async def test_fair_limit_includes_new_seasons_before_old_backlog_is_drained(pg_factory, tmp_path):
    previous_progress = datetime.now(UTC) - timedelta(days=20)
    clan_id, _ = await seed(
        pg_factory,
        season="2026-01",
        tag="#P00",
        status="FAILED_RETRYABLE",
        updated_at=previous_progress,
    )
    for month in range(1, 11):
        for number in range(3):
            await seed(
                pg_factory,
                clan_id=clan_id,
                season=f"2026-{month:02}",
                tag=f"#P{'PYLQGRJCUV'[month - 1]}{'028'[number]}",
                status="FAILED_RETRYABLE",
                updated_at=previous_progress + timedelta(hours=month),
            )
    client = Client(war_result=ClashApiUnavailable("deferred", retry_after=3600))
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert len(client.war_calls) == 8
    await Tracker(pg_factory, client, tmp_path, FakeBot()).sync_all()
    assert len(client.war_calls) == 16
    async with pg_factory() as session:
        served = set(
            (
                await session.scalars(
                    select(CWLDiscovery.season).where(CWLDiscovery.war_tag.in_(client.war_calls))
                )
            ).all()
        )
        assert len(served) == 10


async def test_clans_remain_isolated_and_outbox_runs_after_group_failure(pg_factory, tmp_path):
    clan_id, _ = await seed(pg_factory)
    async with pg_factory() as session:
        other = await make_user(session, 88002)
        clan = await make_clan(session, "#Q8G", other)
        await OutboxService(session).reserve(
            clan_id, "TEST_MESSAGE", "existing-intent", {"text": "Pending intent"}
        )
        await session.commit()
        other_id = clan.id
    await seed(pg_factory, clan_id=other_id)
    client, bot = Client(RuntimeError("group failure")), FakeBot()
    tracker = Tracker(pg_factory, client, tmp_path, bot)
    await tracker.sync_all()
    await tracker.deliver_outbox()
    assert set(client.normal_calls) == {"#P0LYQ2", "#Q8G"}
    assert client.war_calls == ["#2PQL", "#2PQL"]
    assert bot.messages == [88001]
    async with pg_factory() as session:
        wars = (await session.scalars(select(CWLWar))).all()
        assert {war.clan_id for war in wars} == {clan_id, other_id}
        for model in (PlayerWarStatistic, Recommendation):
            assert await session.scalar(select(func.count()).select_from(model)) == 0
        assert await session.scalar(select(func.count()).select_from(OutboxMessage)) == 1


async def test_concurrent_passes_do_not_duplicate_war_or_overwrite_new_group_state(
    pg_factory, tmp_path
):
    clan_id, _ = await seed(pg_factory)
    entered, release = asyncio.Event(), asyncio.Event()

    class SlowClient(Client):
        async def get_cwl_war(self, tag):
            self.war_calls.append(tag)
            entered.set()
            await release.wait()
            return final_war()

    client = SlowClient(group("2026-09", "inWar"))
    first = Tracker(pg_factory, client, tmp_path, FakeBot())
    second = Tracker(pg_factory, client, tmp_path, FakeBot())
    task = asyncio.create_task(first.sync_all())
    await asyncio.wait_for(entered.wait(), 5)
    try:
        await asyncio.wait_for(second.sync_all(), 5)
        await asyncio.wait_for(second._persist_cwl(clan_id, group("2026-09", "ended")), 5)
        assert client.war_calls == ["#2PQL"]
    finally:
        release.set()
        await asyncio.wait_for(task, 5)
    await second.sync_all()
    assert client.war_calls == ["#2PQL"]
    async with pg_factory() as session:
        season = await session.scalar(select(CWLSeason))
        assert season.state == "ended" and season.group_snapshot == group("2026-09", "ended")
