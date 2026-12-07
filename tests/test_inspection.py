from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from test_postgres_integration import fixture, make_clan, make_user
from test_release_regressions import complete_payload

from app.bot.inspection_views import render_inspection
from app.models import (
    Clan,
    ClanAdmin,
    CWLSeason,
    Notification,
    OutboxMessage,
    PlayerWarStatistic,
    Recommendation,
    War,
    WarMember,
)
from app.services.cwl_service import CWLService
from app.services.inspection_service import CWLSeasonOverviewQueryService, WarRoomQueryService
from app.services.report_service import ReportService
from app.services.war_sync_service import WarPayloadSource, WarSyncService


def large_payload(size: int, state: str) -> dict:
    payload = complete_payload(state)
    payload["teamSize"] = size
    payload["clan"]["members"] = [
        {
            "tag": f"#P{index}",
            "name": ("Игрок 🏰 <>&" * 10)[:128],
            "townhallLevel": 16,
            "mapPosition": index,
            "attacks": []
            if index % 3 == 0
            else [
                {
                    "attackerTag": f"#P{index}",
                    "defenderTag": "#Q1",
                    "stars": 1,
                    "destructionPercentage": 50,
                    "order": index,
                }
            ],
        }
        for index in range(1, size + 1)
    ]
    payload["opponent"]["members"] = [
        {"tag": f"#Q{index}", "name": "Opponent", "townhallLevel": 16, "mapPosition": index}
        for index in range(1, size + 1)
    ]
    return payload


@pytest.mark.parametrize("size", [15, 30, 50])
@pytest.mark.parametrize("state", ["preparation", "inWar", "warEnded"])
async def test_war_room_pagination_filters_historical_details_and_readonly(pg_factory, size, state):
    payload = large_payload(size, state)
    async with pg_factory() as session:
        owner = await make_user(session, 80001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await session.commit()
        clan_id, war_id = clan.id, war.id
    query = WarRoomQueryService(pg_factory)
    dto = await query.read(80001, clan_id, war_id)
    assert f"Состав: {size}/{size}" in dto.title
    assert len(dto.sections["zero"]) == size // 3
    assert len(dto.sections["one"]) == size - size // 3
    assert len(dto.sections["bad"]) == size - size // 3
    for tab in ("all", "zero", "one", "remaining", "recent", "bad"):
        for page in range(9):
            screen = render_inspection(dto, 80001, "wr1", tab, page)
            assert len(screen.text) <= 4096
            for row in screen.keyboard.inline_keyboard:
                for button in row:
                    assert len(button.callback_data.encode()) <= 64
    player_id = dto.sections["all"][0][1]
    detail = await query.read(80001, clan_id, war_id, player_id)
    assert "<>&" in detail.sections["player"][0][0]
    assert "1≤1 AND 50≤50" in detail.sections["player"][1][0]
    assert "TH16" in detail.sections["player"][0][0]
    orders = [int(row.split()[1]) for row, _ in dto.sections["recent"]]
    assert orders == sorted(orders, reverse=True)
    async with pg_factory() as session:
        for model in (Recommendation, OutboxMessage, Notification, PlayerWarStatistic):
            assert await session.scalar(select(func.count()).select_from(model)) == 0
        assert await session.scalar(select(func.count()).select_from(War)) == 1
        assert await session.scalar(select(func.count()).select_from(WarMember)) == size


async def test_war_room_actor_and_object_tenant_scope_and_old_callback(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 81001)
        outsider = await make_user(session, 81002)
        clan = await make_clan(session, "#P0LYQ2", owner)
        foreign = await make_clan(session, "#Q8G", outsider)
        old = await WarSyncService(session).sync_normal_war(
            clan, complete_payload(), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await session.commit()
        clan_id, foreign_id, old_id = clan.id, foreign.id, old.id
    query = WarRoomQueryService(pg_factory)
    with pytest.raises(PermissionError):
        await query.read(81002, clan_id, old_id)
    with pytest.raises(PermissionError):
        await query.read(81001, foreign_id, old_id)
    with pytest.raises(PermissionError):
        await query.read(81001, clan_id, old_id, 999999)
    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        payload = complete_payload()
        payload.update(
            preparationStartTime="20261005T120000.000Z",
            startTime="20261006T120000.000Z",
            endTime="20261007T120000.000Z",
        )
        payload["clan"]["members"][0].update(name="Changed name", townhallLevel=18)
        new = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await session.commit()
        new_id = new.id
    old_view = await query.read(81001, clan_id, old_id)
    assert old_view.object_id == old_id != new_id
    assert "Sanitized Player" in old_view.sections["all"][0][0]
    assert "TH16" in old_view.sections["all"][0][0]
    assert "перестала наблюдаться" in old_view.title
    async with pg_factory() as session:
        await session.execute(ClanAdmin.__table__.delete().where(ClanAdmin.clan_id == clan_id))
        await session.commit()
    with pytest.raises(PermissionError):
        await query.read(81001, clan_id, old_id)


async def test_empty_unknown_and_expired_war_room(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 82001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await session.commit()
        clan_id = clan.id
    query = WarRoomQueryService(pg_factory)
    assert "ещё не наблюдалась" in (await query.read(82001, clan_id)).title
    async with pg_factory() as session:
        clan = await session.get(Clan, clan_id)
        war = await WarSyncService(session).sync_normal_war(
            clan, complete_payload("inWar"), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        war.end_time = datetime.now(UTC) - timedelta(seconds=1)
        war.analytics_settings_snapshot = dict(
            war.analytics_settings_snapshot, provenance="legacy_inferred"
        )
        await session.commit()
    dto = await query.read(82001, clan_id)
    assert "ожидаем финальный snapshot" in dto.title
    assert "legacy_inferred" in dto.title
    assert "Неполные данные" in dto.title
    assert "Нет данных" in render_inspection(dto, 82001, "wr1", "zero", 999).text


@pytest.mark.parametrize("side", ["clan", "opponent"])
async def test_cwl_overview_own_round_readiness_participation_and_readonly(
    pg_factory, tmp_path, side
):
    payload = fixture("cwl_war.json")
    payload["teamSize"] = 1
    if side == "opponent":
        payload["clan"], payload["opponent"] = payload["opponent"], payload["clan"]
    async with pg_factory() as session:
        owner = await make_user(session, 83001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await CWLService(session).sync_war(
            clan, "2026-09", 1, "#2PQL", payload, group_state="ended"
        )
        season = await session.get(CWLSeason, war.cwl_season_id)
        season.group_snapshot = {
            "rounds": [{"warTags": ["#2PQL"]}, {"warTags": ["#0"]}],
            "clans": [
                {
                    "tag": clan.clan_tag,
                    "members": [
                        {"tag": "#2PP", "name": "Historical"},
                        {"tag": "#ABSENT", "name": "Baseline"},
                    ],
                }
            ],
        }
        report = await ReportService(session, tmp_path).generate_cwl(war, clan)
        from pathlib import Path

        path = Path(report.file_path)
        await session.commit()
        clan_id, season_id, war_id = clan.id, season.id, war.id
    query = CWLSeasonOverviewQueryService(pg_factory)
    dto = await query.read(83001, clan_id, season_id)
    assert "REPORT_READY" in dto.sections["rounds"][0][0]
    assert "NOT_ANNOUNCED" in dto.sections["rounds"][1][0]
    assert any("1:✅" in row for row, _ in dto.sections["participants"])
    assert any("1:·" in row for row, _ in dto.sections["participants"])
    for tab in ("overview", "rounds", "participants", "seasons"):
        screen = render_inspection(dto, 83001, "cw1", tab, 999)
        assert len(screen.text) <= 4096
        assert all(
            len(button.callback_data.encode()) <= 64
            for row in screen.keyboard.inline_keyboard
            for button in row
        )
    day = await query.read(83001, clan_id, season_id, war_id)
    assert report.file_name in day.sections["day"][0][0]
    old_player_key = next(key for row, key in dto.sections["participants"] if "#2PP" in row)
    async with pg_factory() as session:
        stored = await session.get(CWLSeason, season_id)
        snapshot = dict(stored.group_snapshot)
        snapshot["clans"][0]["members"].insert(
            0, {"tag": "#0BEFORE", "name": "New earlier participant"}
        )
        stored.group_snapshot = snapshot
        from sqlalchemy.orm.attributes import flag_modified

        flag_modified(stored, "group_snapshot")
        await session.commit()
    detail = await query.read(83001, clan_id, season_id, old_player_key)
    assert "#2PP" in detail.sections["player"][0][0]
    assert "#0BEFORE" not in detail.sections["player"][0][0]
    path.unlink()
    assert (
        "REPORT_MISSING" in (await query.read(83001, clan_id, season_id)).sections["rounds"][0][0]
    )
    assert not path.exists()
    async with pg_factory() as session:
        for model in (War, PlayerWarStatistic, Recommendation, Notification, OutboxMessage):
            assert await session.scalar(select(func.count()).select_from(model)) == 0


async def test_cwl_no_season_unknown_round_and_forged_season(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 84001)
        other = await make_user(session, 84002)
        clan = await make_clan(session, "#P0LYQ2", owner)
        foreign = await make_clan(session, "#Q8G", other)
        season = CWLSeason(clan_id=foreign.id, season="2026-09", state="inWar")
        session.add(season)
        await session.commit()
        clan_id, foreign_season_id = clan.id, season.id
    query = CWLSeasonOverviewQueryService(pg_factory)
    assert "пока нет" in (await query.read(84001, clan_id)).title
    with pytest.raises(PermissionError):
        await query.read(84001, clan_id, foreign_season_id)
    async with pg_factory() as session:
        season = CWLSeason(
            clan_id=clan_id,
            season="2026-10",
            state="preparation",
            group_snapshot={"rounds": [{"warTags": ["#8YVQ"]}]},
        )
        session.add(season)
        await session.commit()
    dto = await query.read(84001, clan_id)
    assert "DISCOVERY_PENDING" in dto.sections["overview"][0][0]
    assert "не полный сезонный состав" in dto.title
