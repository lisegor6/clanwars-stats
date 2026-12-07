from copy import deepcopy

import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from test_postgres_integration import FakeBot, FullTrackerClient, fixture, make_clan, make_user
from test_release_regressions import complete_payload

from app.models import CWLDiscovery, CWLSeason, ExcelReport, PlayerWarStatistic, War
from app.services.cwl_service import CWLService
from app.services.inspection_service import CWLSeasonOverviewQueryService
from app.services.tracker import Tracker

pytestmark = pytest.mark.asyncio


async def test_normal_report_tracks_refined_final_snapshot(pg_factory, tmp_path):
    final = complete_payload("warEnded")
    final["clan"]["attacks"], final["opponent"]["attacks"] = 1, 0
    partial = deepcopy(final)
    partial["clan"]["members"][0]["attacks"] = []
    async with pg_factory() as session:
        user = await make_user(session, 71001)
        clan = await make_clan(session, "#P0LYQ2", user)
        await session.commit()
        clan_id = clan.id
    tracker = Tracker(pg_factory, FullTrackerClient(final), tmp_path, FakeBot())
    await tracker._persist_normal(clan_id, partial)
    await tracker._persist_normal(clan_id, final)
    async with pg_factory() as session:
        war = await session.scalar(select(War))
        stats = await session.scalar(select(PlayerWarStatistic))
        report = await session.scalar(select(ExcelReport))
        assert war.data_completeness == "COMPLETE"
        assert stats.actual_attacks == 1
        sheet = load_workbook(report.file_path).active
        assert (
            sheet["C2"].value == final["clan"]["members"][0]["attacks"][0]["destructionPercentage"]
        ), "Excel must agree with refined final database facts"


class CWLClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    async def get_cwl_war(self, tag):
        self.calls += 1
        return deepcopy(self.payload)


async def test_partial_ended_cwl_discovery_not_terminal(pg_factory, tmp_path):
    payload = fixture("cwl_war.json")
    payload["teamSize"] = 1
    partial = deepcopy(payload)
    partial["clan"]["members"] = []
    client = CWLClient(partial)
    group = {"season": "2026-09", "state": "ended", "rounds": [{"warTags": ["#2PQL"]}], "clans": []}
    async with pg_factory() as session:
        user = await make_user(session, 72001)
        clan = await make_clan(session, "#P0LYQ2", user)
        await session.commit()
        clan_id = clan.id
    tracker = Tracker(pg_factory, client, tmp_path, FakeBot())
    await tracker._persist_cwl(clan_id, group)
    async with pg_factory() as session:
        discovery = await session.scalar(select(CWLDiscovery))
        assert discovery.status != "OWN_COMPLETE", (
            "A partial final snapshot must remain recoverable, not stop polling forever"
        )


async def test_existing_cwl_war_displays_discovery_error(pg_factory):
    payload = fixture("cwl_war.json")
    payload.update(teamSize=1, state="inWar")
    async with pg_factory() as session:
        user = await make_user(session, 73001)
        clan = await make_clan(session, "#P0LYQ2", user)
        war = await CWLService(session).sync_war(
            clan, "2026-09", 1, "#2PQL", payload, group_state="inWar"
        )
        season = await session.get(CWLSeason, war.cwl_season_id)
        season.group_snapshot = {"rounds": [{"warTags": ["#2PQL"]}]}
        session.add(
            CWLDiscovery(
                clan_id=clan.id,
                season="2026-09",
                war_tag="#2PQL",
                round_index=1,
                status="FAILED_RETRYABLE",
                last_error="ClashApiUnavailable",
            )
        )
        await session.commit()
        clan_id = clan.id
    dto = await CWLSeasonOverviewQueryService(pg_factory).read(73001, clan_id)
    assert "API_RETRYABLE_ERROR" in dto.sections["overview"][0][0], (
        "Known game state must not erase independent discovery error"
    )


async def test_cwl_late_times_filled(pg_factory):
    final = fixture("cwl_war.json")
    final["teamSize"] = 1
    partial = deepcopy(final)
    partial.pop("startTime", None)
    partial.pop("endTime", None)
    async with pg_factory() as session:
        user = await make_user(session, 74001)
        clan = await make_clan(session, "#P0LYQ2", user)
        service = CWLService(session)
        war = await service.sync_war(clan, "2026-09", 1, "#2PQL", partial, group_state="ended")
        assert war.start_time is None
        await service.sync_war(clan, "2026-09", 1, "#2PQL", final, group_state="ended")
        assert war.start_time is not None and war.end_time is not None, (
            "Late CWL timestamps must update persisted fields, not raw JSON only"
        )


async def test_cwl_stale_lifecycle_does_not_regress(pg_factory):
    payload = fixture("cwl_war.json")
    payload["teamSize"] = 1
    async with pg_factory() as session:
        user = await make_user(session, 75001)
        clan = await make_clan(session, "#P0LYQ2", user)
        service = CWLService(session)
        war = await service.sync_war(clan, "2026-09", 1, "#2PQL", payload, group_state="ended")
        assert war.state == "warEnded"
        stale = deepcopy(payload)
        stale["state"] = "preparation"
        await service.sync_war(clan, "2026-09", 1, "#2PQL", stale, group_state="ended")
        assert war.state == "warEnded", "A stale CWL payload must not reverse a known final state"


async def test_cwl_group_baseline_does_not_hide_observed_participant(pg_factory):
    payload = fixture("cwl_war.json")
    payload["teamSize"] = 1
    async with pg_factory() as session:
        user = await make_user(session, 76001)
        clan = await make_clan(session, "#P0LYQ2", user)
        war = await CWLService(session).sync_war(
            clan, "2026-09", 1, "#2PQL", payload, group_state="ended"
        )
        season = await session.get(CWLSeason, war.cwl_season_id)
        season.group_snapshot = {
            "rounds": [{"warTags": ["#2PQL"]}],
            "clans": [
                {
                    "tag": clan.clan_tag,
                    "members": [{"tag": "#OTHER", "name": "Incomplete baseline"}],
                }
            ],
        }
        await session.commit()
        clan_id = clan.id
    dto = await CWLSeasonOverviewQueryService(pg_factory).read(76001, clan_id)
    observed_tag = payload["clan"]["members"][0]["tag"]
    assert any(observed_tag in row for row, key in dto.sections["participants"]), (
        "Known day participant must not disappear when group baseline is incomplete"
    )
