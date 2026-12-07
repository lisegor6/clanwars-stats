"""Permanent regressions from the independent release audit (disposable DB only)."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select
from test_postgres_integration import FakeBot, FullTrackerClient, fixture, make_clan, make_user
from test_release_regressions import complete_payload

from app.models import CWLDiscovery, CWLSeason, ExcelReport, OutboxMessage, War
from app.services.cwl_service import CWLService
from app.services.inspection_service import CWLSeasonOverviewQueryService
from app.services.report_service import ReportService
from app.services.tracker import Tracker


async def test_claim_pins_old_version_and_sent_is_never_requeued(pg_factory, tmp_path):
    import asyncio

    from test_release_regressions import report_job

    from app.models import OutboxDelivery
    from app.services.outbox_service import OutboxWorker

    _, clan_id, job_id, delivery_id = await report_job(pg_factory, tmp_path)
    reached, resume = asyncio.Event(), asyncio.Event()
    bot = FakeBot()
    worker = OutboxWorker(pg_factory, bot, tmp_path)
    original = worker._ensure_report_file

    async def paused(job, delivery=None, **kwargs):
        reached.set()
        await resume.wait()
        return await original(job, delivery, **kwargs)

    worker._ensure_report_file = paused
    task = asyncio.create_task(worker._deliver_recipient(job_id, delivery_id))
    await asyncio.wait_for(reached.wait(), 5)
    async with pg_factory() as session:
        claimed = await session.get(OutboxDelivery, delivery_id)
        old_payload = dict(claimed.report_payload)
    final = complete_payload("warEnded")
    final["clan"]["attacks"], final["opponent"]["attacks"] = 1, 0
    tracker = Tracker(pg_factory, FullTrackerClient(final), tmp_path, FakeBot())
    await tracker._persist_normal(clan_id, final)
    Path(old_payload["file_path"]).unlink()  # Recovery must reconstruct pinned facts.
    resume.set()
    await asyncio.wait_for(task, 5)
    async with pg_factory() as session:
        sent = await session.get(OutboxDelivery, delivery_id)
        current = await session.scalar(select(ExcelReport))
        assert sent.status == "SENT"
        assert sent.report_payload["source_revision"] == old_payload["source_revision"]
        assert current.source_revision != sent.report_payload["source_revision"]
        assert load_workbook(sent.report_payload["file_path"]).active["O2"].value == "PARTIAL"
        assert load_workbook(current.file_path).active["O2"].value == "COMPLETE"
    from app.services.bot_application_service import BotApplicationService

    screen = await BotApplicationService(pg_factory, None, set()).reports_screen(clan_id)
    assert "текущую версию получили: 0" in screen
    await worker.deliver_pending()
    await tracker._persist_normal(clan_id, final)
    await worker.deliver_pending()
    assert len(bot.documents) == 1


class CWLClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    async def get_cwl_war(self, tag):
        self.calls += 1
        return deepcopy(self.payload)


async def setup_clan(factory, actor=71001):
    async with factory() as session:
        user = await make_user(session, actor)
        clan = await make_clan(session, "#P0LYQ2", user)
        await session.commit()
        return clan.id


async def test_normal_report_refinement_and_100_identical_snapshots(pg_factory, tmp_path):
    clan_id = await setup_clan(pg_factory)
    final = complete_payload("warEnded")
    final["clan"]["attacks"], final["opponent"]["attacks"] = 1, 0
    partial = deepcopy(final)
    partial["clan"]["members"][0]["attacks"] = []
    tracker = Tracker(pg_factory, FullTrackerClient(final), tmp_path, FakeBot())
    await tracker._persist_normal(clan_id, partial)
    async with pg_factory() as session:
        old = await session.scalar(select(ExcelReport))
        old_path = old.file_path
        assert load_workbook(old_path).active["C2"].value == "—"
    await tracker._persist_normal(clan_id, final)
    async with pg_factory() as session:
        report = await session.scalar(select(ExcelReport))
        job = await session.scalar(select(OutboxMessage))
        assert report.file_path != old_path
        assert Path(old_path).exists()
        assert load_workbook(report.file_path).active["C2"].value == 50
        assert load_workbook(report.file_path).active["O2"].value == "COMPLETE"
        assert job.payload["file_path"] == report.file_path
        before = (report.file_path, report.checksum, report.generated_at, report.revision_history)
        war = await session.scalar(select(War))
        from app.models import Clan

        clan = await session.get(Clan, clan_id)
        for _ in range(100):
            same = await ReportService(session, tmp_path).generate_normal(war, clan)
            assert (
                same.file_path,
                same.checksum,
                same.generated_at,
                same.revision_history,
            ) == before


async def test_partial_cwl_reconciles_and_budget_is_bounded(pg_factory, tmp_path):
    clan_id = await setup_clan(pg_factory)
    full = fixture("cwl_war.json")
    full["teamSize"] = 1
    partial = deepcopy(full)
    partial["clan"]["members"] = []
    client = CWLClient(partial)
    group = {"season": "2026-09", "state": "ended", "rounds": [{"warTags": ["#2PQL"]}], "clans": []}
    tracker = Tracker(pg_factory, client, tmp_path, FakeBot())
    await tracker._persist_cwl(clan_id, group)
    async with pg_factory() as session:
        discovery = await session.scalar(select(CWLDiscovery))
        assert discovery.status == "OWN_RECONCILING"
        discovery.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    client.payload = full
    await tracker._persist_cwl(clan_id, group)
    async with pg_factory() as session:
        discovery = await session.scalar(select(CWLDiscovery))
        assert discovery.status == "OWN_COMPLETE"
        discovery.status = "OWN_RECONCILING"
        discovery.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        discovery.reconciliation_attempts = 24
        await session.commit()
    calls = client.calls
    await tracker._persist_cwl(clan_id, group)
    assert client.calls == calls
    async with pg_factory() as session:
        discovery = await session.scalar(select(CWLDiscovery))
        assert discovery.status == "OWN_FINAL_PARTIAL"


async def test_known_cwl_error_and_truncated_baseline_visible(pg_factory):
    clan_id = await setup_clan(pg_factory)
    from app.models import Clan

    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        payload = fixture("cwl_war.json")
        payload.update(teamSize=1, state="inWar")
        war = await CWLService(session).sync_war(
            clan, "2026-09", 1, "#2PQL", payload, group_state="inWar"
        )
        season = await session.get(CWLSeason, war.cwl_season_id)
        season.group_snapshot = {
            "rounds": [{"warTags": ["#2PQL"]}],
            "clans": [{"tag": clan.clan_tag, "members": [{"tag": "#OTHER", "name": "Truncated"}]}],
        }
        session.add(
            CWLDiscovery(
                clan_id=clan_id,
                season="2026-09",
                war_tag="#2PQL",
                round_index=1,
                status="FAILED_RETRYABLE",
                last_error="ClashApiUnavailable",
            )
        )
        await session.commit()
    dto = await CWLSeasonOverviewQueryService(pg_factory).read(71001, clan_id)
    assert "API_RETRYABLE_ERROR" in dto.sections["overview"][0][0]
    assert dto.day_states[0].game_state == "inWar"
    assert dto.day_states[0].errors == ("ClashApiUnavailable",)
    tag = payload["clan"]["members"][0]["tag"]
    assert any(tag in row for row, _ in dto.sections["participants"])


async def test_cwl_late_times_and_monotonic_lifecycle(pg_factory):
    clan_id = await setup_clan(pg_factory)
    from app.models import Clan

    full = fixture("cwl_war.json")
    full["teamSize"] = 1
    partial = deepcopy(full)
    partial.pop("startTime", None)
    partial.pop("endTime", None)
    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        service = CWLService(session)
        war = await service.sync_war(clan, "2026-09", 1, "#2PQL", partial, group_state="ended")
        assert war.start_time is None
        await service.sync_war(clan, "2026-09", 1, "#2PQL", full, group_state="ended")
        assert war.start_time and war.end_time
        timestamp = war.last_snapshot_at
        stale = deepcopy(full)
        stale["state"] = "preparation"
        await service.sync_war(clan, "2026-09", 1, "#2PQL", stale, group_state="ended")
        assert war.state == "warEnded" and war.last_snapshot_at == timestamp
        assert war.diagnostic


async def test_cwl_retains_known_dates_attacks_and_rejects_conflicts(pg_factory):
    from app.models import Clan

    clan_id = await setup_clan(pg_factory)
    full = fixture("cwl_war.json")
    full["teamSize"] = 1
    async with pg_factory() as session:
        service = CWLService(session)
        clan = await session.get(Clan, clan_id)
        war = await service.sync_war(clan, "2026-09", 1, "#2PQL", full, group_state="ended")
        dates = war.start_time, war.end_time
        no_times = deepcopy(full)
        no_times.pop("startTime", None)
        no_times.pop("endTime", None)
        no_times["clan"]["members"][0]["attacks"] = []
        await service.sync_war(clan, "2026-09", 1, "#2PQL", no_times, group_state="ended")
        assert (war.start_time, war.end_time) == dates
        assert war.data_completeness == "PARTIAL"
        assert "omitted" in war.diagnostic
        before = war.last_snapshot_at
        conflict = deepcopy(full)
        conflict["endTime"] = "20261001T120000.000Z"
        await service.sync_war(clan, "2026-09", 1, "#2PQL", conflict, group_state="ended")
        assert (war.start_time, war.end_time) == dates
        assert war.last_snapshot_at == before
        assert "contradictory" in war.diagnostic


async def test_cwl_season_baseline_retained_after_group_truncation(pg_factory, tmp_path):
    clan_id = await setup_clan(pg_factory)
    group = {
        "season": "2026-09",
        "state": "ended",
        "rounds": [],
        "clans": [{"tag": "#P0LYQ2", "members": [{"tag": "#BASE", "name": "First name"}]}],
    }
    tracker = Tracker(pg_factory, CWLClient({}), tmp_path, FakeBot())
    await tracker._persist_cwl(clan_id, group)
    group["clans"][0]["members"] = [{"tag": "#NEW", "name": "New player"}]
    await tracker._persist_cwl(clan_id, group)
    dto = await CWLSeasonOverviewQueryService(pg_factory).read(71001, clan_id)
    assert any("#BASE" in row for row, _ in dto.sections["participants"])
    assert any("#NEW" in row for row, _ in dto.sections["participants"])
    async with pg_factory() as session:
        season = await session.scalar(select(CWLSeason))
        assert season.participant_baseline["#BASE"]["source"] == "GROUP_OBSERVED"


async def test_missing_normal_end_time_does_not_rollback_ingestion(pg_factory, tmp_path):
    clan_id = await setup_clan(pg_factory)
    final = complete_payload("warEnded")
    final.pop("endTime")
    tracker = Tracker(pg_factory, FullTrackerClient(final), tmp_path, FakeBot())
    await tracker._persist_normal(clan_id, final)
    async with pg_factory() as session:
        war = await session.scalar(select(War))
        report = await session.scalar(select(ExcelReport))
        assert war and war.end_time is None
        assert "unknown-date" in report.file_name


async def test_worst_case_reminder_uses_summary_not_silent_truncation(pg_factory, tmp_path):
    from app.models import Clan
    from app.services.analytics_service import WarAnalyticsService
    from app.services.war_sync_service import WarPayloadSource, WarSyncService

    payload = complete_payload("inWar")
    payload["teamSize"] = 50
    for side in ("clan", "opponent"):
        prototype = payload[side]["members"][0]
        payload[side]["members"] = [
            dict(prototype, tag=f"#{side}{i}", name="😀" * 128, mapPosition=i + 1, attacks=[])
            for i in range(50)
        ]
    clan_id = await setup_clan(pg_factory)
    tracker = Tracker(pg_factory, FullTrackerClient(payload), tmp_path, FakeBot())
    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await WarAnalyticsService(session).rebuild_war(war, clan)
        text = await tracker._missing_notification_text(session, war, "6h")
        assert len(text.encode("utf-16-le")) // 2 <= 4096
        assert "50 участников" in text and "100 атак" in text
        assert "War Room" in text


async def test_frozen_rules_not_live_clan_settings_define_revision(pg_factory, tmp_path):
    from app.models import Clan

    clan_id = await setup_clan(pg_factory)
    final = complete_payload("warEnded")
    tracker = Tracker(pg_factory, FullTrackerClient(final), tmp_path, FakeBot())
    await tracker._persist_normal(clan_id, final)
    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        report = await session.scalar(select(ExcelReport))
        war = await session.scalar(select(War))
        before = report.source_revision, report.file_path
        clan.settings = {
            **clan.settings,
            "bad_attack_stars_threshold": 3,
            "bad_attack_percentage_threshold": 100,
        }
        unchanged = await ReportService(session, tmp_path).generate_normal(war, clan)
        assert (unchanged.source_revision, unchanged.file_path) == before


async def test_partial_normal_roster_and_changed_result_produce_new_cells(pg_factory, tmp_path):
    clan_id = await setup_clan(pg_factory)
    final = complete_payload("warEnded")
    final["clan"]["attacks"], final["opponent"]["attacks"] = 1, 0
    tracker = Tracker(pg_factory, FullTrackerClient(final), tmp_path, FakeBot())
    empty = deepcopy(final)
    empty["clan"]["members"] = []
    await tracker._persist_normal(clan_id, empty)
    async with pg_factory() as session:
        empty_path = (await session.scalar(select(ExcelReport))).file_path
        assert load_workbook(empty_path).active.max_row == 1
    await tracker._persist_normal(clan_id, final)
    async with pg_factory() as session:
        report = await session.scalar(select(ExcelReport))
        before = report.source_revision
        assert load_workbook(report.file_path).active["C2"].value == 50
    final["clan"]["members"][0]["attacks"][0].update(stars=3, destructionPercentage=100)
    await tracker._persist_normal(clan_id, final)
    async with pg_factory() as session:
        report = await session.scalar(select(ExcelReport))
        assert report.source_revision != before
        sheet = load_workbook(report.file_path).active
        assert sheet["C2"].value == 100 and sheet["D2"].value == 3


async def test_final_cwl_missing_counter_or_time_remains_partial(pg_factory):
    from app.models import Clan

    clan_id = await setup_clan(pg_factory)
    payload = fixture("cwl_war.json")
    payload["teamSize"] = 1
    payload["clan"].pop("attacks")
    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        war = await CWLService(session).sync_war(
            clan, "2026-09", 1, "#2PQL", payload, group_state="ended"
        )
        assert war.data_completeness == "PARTIAL"
