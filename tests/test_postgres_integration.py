from __future__ import annotations

import asyncio
import copy
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiogram import Dispatcher
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.filters import CommandObject
from aiogram.methods import SendMessage
from sqlalchemy import func, select

from app.api.exceptions import ClashApiNotFound, ClashApiUnavailable
from app.bot.handlers import register_handlers, router
from app.models import (
    AdminUser,
    Attack,
    Clan,
    ClanAdmin,
    CWLDiscovery,
    CWLExcelReport,
    CWLSeason,
    CWLWarMember,
    Notification,
    OutboxDelivery,
    OutboxMessage,
    PlayerWarStatistic,
    Recommendation,
    War,
    WarMember,
)
from app.services.authorization_service import AddClanOutcome, AuthorizationService
from app.services.bot_application_service import BotApplicationService
from app.services.clan_service import DEFAULT_SETTINGS, ClanService
from app.services.cwl_service import CWLService
from app.services.maintenance_service import MaintenanceService
from app.services.outbox_service import OutboxService, OutboxWorker
from app.services.recommendation_service import RecommendationService
from app.services.report_service import ReportService
from app.services.tracker import Tracker
from app.services.war_sync_service import WarPayloadSource, WarSyncService

pytestmark = pytest.mark.integration
FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class FakeClanClient:
    @staticmethod
    def normalized_tag(tag: str) -> str:
        return tag.upper()

    async def get_clan(self, tag: str) -> dict:
        return {"tag": tag.upper(), "name": f"Clan {tag}"}


class FakeBot:
    def __init__(self) -> None:
        self.documents: list[int] = []
        self.messages: list[int] = []

    async def send_document(self, chat_id: int, document, caption: str) -> None:
        self.documents.append(chat_id)

    async def send_message(self, chat_id: int, text: str) -> None:
        self.messages.append(chat_id)


class ScriptedBot(FakeBot):
    def __init__(self, scripts: dict[int, list[str]]) -> None:
        super().__init__()
        self.scripts = scripts
        self.calls: Counter[int] = Counter()

    async def send_message(self, chat_id: int, text: str) -> None:
        self.calls[chat_id] += 1
        action = self.scripts.get(chat_id, ["ok"]).pop(0)
        method = SendMessage(chat_id=chat_id, text=text)
        if action == "retry_after":
            raise TelegramRetryAfter(method=method, message="slow down", retry_after=11)
        if action == "forbidden":
            raise TelegramForbiddenError(method=method, message="bot was blocked")
        if action == "network":
            raise TelegramNetworkError(method=method, message="temporary network failure")
        if action == "unknown":
            raise TelegramAPIError(method=method, message="unexpected Telegram error")
        self.messages.append(chat_id)


async def make_user(session, telegram_id: int, *, operator: bool = False) -> AdminUser:
    user = AdminUser(telegram_user_id=telegram_id, is_active=True, is_global_operator=operator)
    session.add(user)
    await session.flush()
    return user


async def make_clan(session, tag: str, owner: AdminUser, *, enabled: bool = True) -> Clan:
    clan = Clan(
        clan_tag=tag,
        clan_name=f"Clan {tag}",
        settings=copy.deepcopy(DEFAULT_SETTINGS),
        enabled=enabled,
        owner_admin_user_id=owner.id,
    )
    session.add(clan)
    await session.flush()
    session.add(ClanAdmin(clan_id=clan.id, admin_user_id=owner.id))
    await session.flush()
    return clan


async def test_existing_clan_cannot_be_taken_or_reenabled_by_another_admin(pg_factory):
    async with pg_factory() as session:
        admin_a = await make_user(session, 1001)
        admin_b = await make_user(session, 1002)
        await make_clan(session, "#P0LYQ2", admin_a)
        clan_b = await make_clan(session, "#Q8G", admin_b, enabled=False)
        await session.commit()

    async with pg_factory() as session:
        admin_a = await session.scalar(select(AdminUser).where(AdminUser.telegram_user_id == 1001))
        result = await ClanService(session, FakeClanClient()).add_clan("#Q8G", admin_a)
        assert result.outcome is AddClanOutcome.EXISTS_WITHOUT_ACCESS
        assert not clan_b.enabled
        assert not await session.scalar(
            select(ClanAdmin.id)
            .join(Clan)
            .where(Clan.clan_tag == "#Q8G", ClanAdmin.admin_user_id == admin_a.id)
        )

    async with pg_factory() as session:
        admin_b = await session.scalar(select(AdminUser).where(AdminUser.telegram_user_id == 1002))
        result = await ClanService(session, FakeClanClient()).add_clan("#Q8G", admin_b)
        assert result.outcome is AddClanOutcome.REENABLED


async def test_global_operator_can_create_but_regular_admin_cannot(pg_factory):
    async with pg_factory() as session:
        regular = await make_user(session, 2001)
        operator = await make_user(session, 2002, operator=True)
        denied = await ClanService(session, FakeClanClient()).add_clan("#2PP", regular)
        created = await ClanService(session, FakeClanClient()).add_clan("#2PP", operator)
        await session.commit()
        assert denied.outcome is AddClanOutcome.OPERATOR_REQUIRED
        assert created.outcome is AddClanOutcome.CREATED
        assert created.clan and created.clan.owner_admin_user_id == operator.id


async def test_concurrent_add_same_tag_has_exactly_one_owner(pg_factory):
    async with pg_factory() as session:
        first = await make_user(session, 2101, operator=True)
        second = await make_user(session, 2102, operator=True)
        await session.commit()
        actor_ids = (first.id, second.id)

    async def add(actor_id: int):
        async with pg_factory() as session:
            actor = await session.get(AdminUser, actor_id)
            result = await ClanService(session, FakeClanClient()).add_clan("#2PP", actor)
            await session.commit()
            return result.outcome

    outcomes = await asyncio.gather(*(add(actor_id) for actor_id in actor_ids))
    assert outcomes.count(AddClanOutcome.CREATED) == 1
    # Depending on whether the second transaction observes the committed row or
    # loses at the unique constraint, its non-mutating result can be either.
    assert (
        sum(
            outcome in {AddClanOutcome.ALREADY_OWNED, AddClanOutcome.EXISTS_WITHOUT_ACCESS}
            for outcome in outcomes
        )
        == 1
    )
    async with pg_factory() as session:
        clan = await session.scalar(select(Clan).where(Clan.clan_tag == "#2PP"))
        assert clan and clan.owner_admin_user_id in actor_ids
        assert (
            await session.scalar(
                select(func.count()).select_from(ClanAdmin).where(ClanAdmin.clan_id == clan.id)
            )
            == 1
        )


async def test_revoke_cancels_unsent_delivery_but_preserves_sent(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 3001)
        target = await make_user(session, 3002)
        clan = await make_clan(session, "#P0LYQ2", owner)
        session.add(ClanAdmin(clan_id=clan.id, admin_user_id=target.id))
        await session.flush()
        job = await OutboxService(session).reserve(
            clan.id, "WAR_REMINDER", "revoke:test", {"text": "x"}
        )
        assert job
        await session.flush()
        pending = OutboxDelivery(
            outbox_message_id=job.id,
            telegram_chat_id=target.telegram_user_id,
            recipient_type="ADMIN_DM",
            admin_user_id=target.id,
            status="FAILED_RETRYABLE",
        )
        sent = OutboxDelivery(
            outbox_message_id=job.id,
            telegram_chat_id=owner.telegram_user_id,
            recipient_type="ADMIN_DM",
            admin_user_id=owner.id,
            status="SENT",
        )
        session.add_all([pending, sent])
        await session.flush()
        await AuthorizationService(session).revoke_admin(owner, clan, target.telegram_user_id)
        await session.commit()
        assert pending.status == "CANCELLED"
        assert sent.status == "SENT"


async def test_send_time_authorization_blocks_stale_revoked_recipient(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 3051)
        target = await make_user(session, 3052)
        clan = await make_clan(session, "#P0LYQ2", owner)
        session.add(ClanAdmin(clan_id=clan.id, admin_user_id=target.id))
        job = await OutboxService(session).reserve(
            clan.id, "WAR_REMINDER", "revoke:race", {"text": "must not send"}
        )
        assert job
        await session.flush()
        delivery = OutboxDelivery(
            outbox_message_id=job.id,
            telegram_chat_id=target.telegram_user_id,
            recipient_type="ADMIN_DM",
            admin_user_id=target.id,
            status="PENDING",
            next_attempt_at=datetime.now(UTC),
        )
        session.add(delivery)
        await session.flush()
        await session.execute(
            ClanAdmin.__table__.delete().where(
                ClanAdmin.clan_id == clan.id, ClanAdmin.admin_user_id == target.id
            )
        )
        await session.commit()
        job_id = job.id

    bot = FakeBot()
    assert not await OutboxWorker(pg_factory, bot, tmp_path)._deliver_one(job_id)
    assert bot.messages == []
    async with pg_factory() as session:
        delivery = await session.scalar(
            select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == job_id)
        )
        assert delivery and delivery.status == "CANCELLED"


async def test_authorization_policy_bootstrap_access_grant_and_edge_cases(pg_factory):
    async with pg_factory() as session:
        policy = AuthorizationService(session)
        assert await policy.bootstrap_user(9999, {100}) is None
        operator = await policy.bootstrap_user(100, {100}, username="root")
        assert operator and operator.is_global_operator
        operator.is_active = False
        restored = await policy.bootstrap_user(100, {100})
        assert restored and restored.is_active
        owner = await make_user(session, 3101)
        outsider = await make_user(session, 3102)
        clan = await make_clan(session, "#P0LYQ2", owner)
        assert await policy.can_access_clan(operator, clan.id)
        assert await policy.can_access_clan(owner, clan.id)
        assert not await policy.can_access_clan(outsider, clan.id)
        with pytest.raises(PermissionError):
            await policy.grant_admin(outsider, clan, 3103)
        assert await policy.grant_admin(owner, clan, 3103)
        assert not await policy.grant_admin(owner, clan, 3103)
        target = await session.scalar(select(AdminUser).where(AdminUser.telegram_user_id == 3103))
        assert target and await policy.can_access_clan(target, clan.id)
        assert await policy.revoke_admin(owner, clan, 123456789) == 0
        with pytest.raises(ValueError):
            await policy.revoke_admin(owner, clan, owner.telegram_user_id)
        with pytest.raises(PermissionError):
            await policy.revoke_admin(outsider, clan, target.telegram_user_id)


async def test_normal_fixture_is_idempotent_and_cwl_source_is_rejected(pg_factory):
    payload = fixture("normal_current_war.json")
    async with pg_factory() as session:
        owner = await make_user(session, 4001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        service = WarSyncService(session)
        for _ in range(3):
            await service.sync_normal_war(clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR)
            await session.flush()
        assert await session.scalar(select(func.count()).select_from(War)) == 1
        assert await session.scalar(select(func.count()).select_from(WarMember)) == 1
        assert await session.scalar(select(func.count()).select_from(Attack)) == 1
        with pytest.raises(ValueError):
            await service.sync_normal_war(clan, payload, source=WarPayloadSource.CWL_WAR)


async def test_recommendation_result_is_persisted_idempotently(pg_factory):
    payload = fixture("normal_current_war.json")
    payload["state"] = "warEnded"
    async with pg_factory() as session:
        owner = await make_user(session, 4051)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war
        from app.services.analytics_service import WarAnalyticsService

        await WarAnalyticsService(session).rebuild_war(war, clan)
        await session.flush()
        service = RecommendationService(session)
        first = await service.for_player(clan, "#2PP")
        second = await service.for_player(clan, "#2PP")
        await session.flush()
        assert first == second
        assert await session.scalar(select(func.count()).select_from(Recommendation)) == 1
        await session.execute(Recommendation.__table__.delete())
        await session.commit()
        clan_id = clan.id

    application = BotApplicationService(pg_factory, FakeClanClient(), {4051})
    assert await application.recommendation(4051, "#P0LYQ2", "#2PP")
    assert "Рекомендации" in await application.recommendations_screen(clan_id)
    async with pg_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Recommendation)) == 0


async def test_war_analytics_uses_frozen_settings_after_clan_setting_change(pg_factory):
    payload = fixture("normal_current_war.json")
    payload["state"] = "warEnded"
    async with pg_factory() as session:
        owner = await make_user(session, 4061)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war and war.analytics_settings_snapshot
        from app.services.analytics_service import WarAnalyticsService

        analytics = WarAnalyticsService(session)
        await analytics.rebuild_war(war, clan)
        await session.flush()
        before = await session.scalar(
            select(PlayerWarStatistic.bad_attacks).where(
                PlayerWarStatistic.war_id == war.id,
                PlayerWarStatistic.player_tag == "#2PP",
            )
        )
        changed = dict(clan.settings)
        changed.update(
            bad_attack_percentage_threshold=100,
            bad_attack_stars_threshold=3,
            bad_attack_operator="OR",
        )
        clan.settings = changed
        await analytics.rebuild_war(war, clan)
        await session.flush()
        after = await session.scalar(
            select(PlayerWarStatistic.bad_attacks).where(
                PlayerWarStatistic.war_id == war.id,
                PlayerWarStatistic.player_tag == "#2PP",
            )
        )
        assert after == before


async def test_not_in_war_is_debounced_and_exact_identity_recovers(pg_factory):
    payload = fixture("normal_current_war.json")
    payload["state"] = "preparation"
    async with pg_factory() as session:
        owner = await make_user(session, 4101)
        clan = await make_clan(session, "#P0LYQ2", owner)
        service = WarSyncService(session)
        war = await service.sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await service.sync_normal_war(
            clan, fixture("not_in_war.json"), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war and war.abandoned_at is None and war.not_in_war_count == 1
        await service.sync_normal_war(
            clan, fixture("not_in_war.json"), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war.abandoned_at is not None
        payload["state"] = "inWar"
        recovered = await service.sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert recovered and recovered.id == war.id
        assert recovered.abandoned_at is None and recovered.not_in_war_count == 0


class FakeCWLClient:
    def __init__(self, own: dict, foreign: dict) -> None:
        self.own = own
        self.foreign = foreign
        self.calls: Counter[str] = Counter()

    async def get_cwl_war(self, tag: str) -> dict:
        self.calls[tag] += 1
        return self.own if tag == "#2PQL" else self.foreign


class FullTrackerClient:
    def __init__(self, normal_payload: dict) -> None:
        self.normal_payload = normal_payload
        self.normal_calls: Counter[str] = Counter()
        self.cwl_calls: Counter[str] = Counter()

    async def get_current_war(self, tag: str) -> dict:
        self.normal_calls[tag] += 1
        if tag == "#Q8G":
            raise ClashApiUnavailable("normal unavailable")
        return copy.deepcopy(self.normal_payload)

    async def get_members(self, _tag: str) -> dict:
        return {"items": [{"tag": "#2PP", "warPreference": "in"}]}

    async def get_league_group(self, tag: str) -> dict:
        self.cwl_calls[tag] += 1
        if tag == "#Q8G":
            raise ClashApiNotFound("not in CWL")
        return {"season": "2026-09", "state": "ended", "rounds": []}

    async def get_cwl_war(self, _tag: str) -> dict:
        raise AssertionError("empty group has no CWL war tags")


class UnavailableCWLClient:
    async def get_cwl_war(self, _tag: str) -> dict:
        raise ClashApiUnavailable("temporary CWL outage")


async def test_foreign_and_completed_cwl_tags_are_fetched_once(pg_factory, tmp_path):
    own = fixture("cwl_war.json")
    # Synthetic fixture contains one player on each side, not a complete team of 15.
    own["teamSize"] = 1
    foreign = copy.deepcopy(own)
    foreign["clan"]["tag"] = "#8YV"
    foreign["opponent"]["tag"] = "#G2R"
    client = FakeCWLClient(own, foreign)
    async with pg_factory() as session:
        owner = await make_user(session, 5001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await session.commit()
        clan_id = clan.id
    tracker = Tracker(pg_factory, client, tmp_path, FakeBot())
    group = fixture("cwl_group.json")
    await tracker._persist_cwl(clan_id, group)
    await tracker._persist_cwl(clan_id, group)
    assert client.calls == Counter({"#2PQL": 1, "#8YVQ": 1, "#G2RJ": 1})
    async with pg_factory() as session:
        statuses = set((await session.scalars(select(CWLDiscovery.status))).all())
        assert {"FOREIGN", "OWN_COMPLETE", "PLACEHOLDER"}.issubset(statuses)
        assert await session.scalar(select(func.count()).select_from(CWLExcelReport)) == 1


async def test_cwl_opponent_side_perspective_and_group_state_are_preserved(pg_factory):
    payload = fixture("cwl_war.json")
    payload["clan"], payload["opponent"] = payload["opponent"], payload["clan"]
    async with pg_factory() as session:
        owner = await make_user(session, 5051)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await CWLService(session).sync_war(
            clan,
            "2026-09",
            1,
            "#2PQL",
            payload,
            group_state="ended",
        )
        await session.flush()
        assert war and war.state == "warEnded"
        season = await session.get(CWLSeason, war.cwl_season_id)
        assert season and season.state == "ended"
        member = await session.scalar(select(CWLWarMember).where(CWLWarMember.cwl_war_id == war.id))
        assert member and member.player_tag == "#2PP"


async def test_cwl_transient_failure_is_persisted_with_backoff(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 5071)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await session.commit()
        clan_id = clan.id

    group = {
        "season": "2026-09",
        "state": "inWar",
        "rounds": [{"warTags": ["#RETRY"]}],
    }
    await Tracker(pg_factory, UnavailableCWLClient(), tmp_path, FakeBot())._persist_cwl(
        clan_id, group
    )
    async with pg_factory() as session:
        discovery = await session.scalar(select(CWLDiscovery))
        assert discovery
        assert discovery.status == "FAILED_RETRYABLE"
        assert discovery.attempts == 1
        assert discovery.next_attempt_at and discovery.last_error == "ClashApiUnavailable"


async def test_tracker_full_cycle_isolates_api_failure_and_persists_health(pg_factory, tmp_path):
    ended = fixture("normal_current_war.json")
    ended["state"] = "warEnded"
    async with pg_factory() as session:
        first_owner = await make_user(session, 5101)
        second_owner = await make_user(session, 5102)
        await make_clan(session, "#P0LYQ2", first_owner)
        await make_clan(session, "#Q8G", second_owner)
        await session.commit()

    client = FullTrackerClient(ended)
    tracker = Tracker(pg_factory, client, tmp_path, FakeBot())
    await tracker.sync_all()
    assert client.normal_calls == Counter({"#P0LYQ2": 1, "#Q8G": 1})
    assert client.cwl_calls == Counter({"#P0LYQ2": 1, "#Q8G": 1})
    async with pg_factory() as session:
        healthy = await session.scalar(select(Clan).where(Clan.clan_tag == "#P0LYQ2"))
        degraded = await session.scalar(select(Clan).where(Clan.clan_tag == "#Q8G"))
        assert healthy and healthy.last_normal_success_at and healthy.last_cwl_success_at
        assert degraded and degraded.last_api_error_category == "ClashApiUnavailable"
        assert degraded.last_cwl_success_at and not degraded.last_normal_success_at
        assert await session.scalar(select(func.count()).select_from(War)) == 1
        assert await session.scalar(select(func.count()).select_from(OutboxMessage)) == 1

    await tracker.deliver_outbox()


async def test_tracker_reserves_one_normal_war_threshold_crossing(pg_factory, tmp_path):
    payload = fixture("normal_current_war.json")
    payload["state"] = "inWar"
    payload["endTime"] = (datetime.now(UTC) + timedelta(hours=6) - timedelta(seconds=60)).strftime(
        "%Y%m%dT%H%M%S.000Z"
    )
    async with pg_factory() as session:
        owner = await make_user(session, 5201)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await session.commit()
        clan_id = clan.id
    tracker = Tracker(pg_factory, FullTrackerClient(payload), tmp_path, FakeBot())
    await tracker._persist_normal(clan_id, payload)
    async with pg_factory() as session:
        war = await session.scalar(select(War).where(War.clan_id == clan_id))
        assert war
        war.last_remaining_seconds = 6 * 3600 + 60
        await session.commit()
    await tracker._persist_normal(clan_id, payload)
    async with pg_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Notification)) == 1
        reminder = await session.scalar(
            select(OutboxMessage).where(OutboxMessage.kind == "WAR_REMINDER")
        )
        assert reminder and reminder.payload["notification_type"] == "6h"


async def test_deleted_report_is_regenerated_without_clash_api(pg_factory, tmp_path):
    payload = fixture("normal_current_war.json")
    payload["state"] = "warEnded"
    async with pg_factory() as session:
        owner = await make_user(session, 6001)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war
        report = await ReportService(session, tmp_path).generate_normal(war, clan)
        await session.flush()
        missing_path = Path(report.file_path)
        missing_path.unlink()
        regenerated = await MaintenanceService(session, tmp_path).regenerate_normal_report(
            report.id, actor_telegram_user_id=owner.telegram_user_id, dry_run=False, requeue=False
        )
        await session.commit()
        assert Path(regenerated.file_path).is_file()
        assert regenerated.checksum


async def test_outbox_regenerates_missing_report_and_delivers_document(pg_factory, tmp_path):
    payload = fixture("normal_current_war.json")
    payload["state"] = "warEnded"
    async with pg_factory() as session:
        owner = await make_user(session, 6051)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, payload, source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        assert war
        report = await ReportService(session, tmp_path).generate_normal(war, clan)
        job = await OutboxService(session).reserve_report(report, clan, "Completed war")
        assert job
        await session.commit()
        report_path = Path(report.file_path)
        report_path.unlink()
        job_id = job.id

    bot = FakeBot()
    assert await OutboxWorker(pg_factory, bot, tmp_path)._deliver_one(job_id)
    assert bot.documents == [6051]
    # Recovery writes a new immutable version instead of replacing a published path.
    async with pg_factory() as session:
        restored = await session.get(OutboxMessage, job_id)
        assert Path(restored.payload["file_path"]).is_file()
    async with pg_factory() as session:
        assert (await session.get(OutboxMessage, job_id)).status == "SENT"


async def test_outbox_group_destination_uses_only_configured_group(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 6061)
        clan = await make_clan(session, "#P0LYQ2", owner)
        settings = copy.deepcopy(clan.settings)
        settings["notification_destination"] = "group"
        clan.settings = settings
        clan.notification_chat_id = -1006061
        job = await OutboxService(session).reserve(
            clan.id, "TEST_MESSAGE", "group:key", {"text": "Reminder"}
        )
        assert job
        await session.commit()
        job_id = job.id

    bot = FakeBot()
    assert await OutboxWorker(pg_factory, bot, tmp_path)._deliver_one(job_id)
    assert bot.messages == [-1006061]
    async with pg_factory() as session:
        delivery = await session.scalar(
            select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == job_id)
        )
        assert delivery and delivery.recipient_type == "GROUP"


async def test_outbox_retry_after_does_not_resend_successful_recipient(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 7001)
        second = await make_user(session, 7002)
        clan = await make_clan(session, "#P0LYQ2", owner)
        session.add(ClanAdmin(clan_id=clan.id, admin_user_id=second.id))
        job = await OutboxService(session).reserve(
            clan.id, "TEST_MESSAGE", "outbox:partial-retry", {"text": "Reminder"}
        )
        assert job
        await session.commit()
        job_id = job.id

    bot = ScriptedBot({7001: ["ok"], 7002: ["retry_after", "ok"]})
    worker = OutboxWorker(pg_factory, bot, tmp_path)
    assert not await worker._deliver_one(job_id)

    async with pg_factory() as session:
        job = await session.get(OutboxMessage, job_id)
        deliveries = list(
            (
                await session.scalars(
                    select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == job_id)
                )
            ).all()
        )
        assert job and job.status == "FAILED_RETRYABLE"
        successful = next(item for item in deliveries if item.telegram_chat_id == 7001)
        throttled = next(item for item in deliveries if item.telegram_chat_id == 7002)
        assert successful.status == "SENT"
        assert throttled.status == "FAILED_RETRYABLE"
        assert throttled.next_attempt_at
        delay = (throttled.next_attempt_at - datetime.now(UTC)).total_seconds()
        assert 9 <= delay <= 11
        job.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        throttled.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()

    assert await worker._deliver_one(job_id)
    assert bot.calls == Counter({7002: 2, 7001: 1})
    async with pg_factory() as session:
        assert (await session.get(OutboxMessage, job_id)).status == "SENT"


async def test_permanent_telegram_error_is_terminal_and_not_retried(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 7101)
        clan = await make_clan(session, "#P0LYQ2", owner)
        job = await OutboxService(session).reserve(
            clan.id, "TEST_MESSAGE", "outbox:permanent", {"text": "Reminder"}
        )
        assert job
        await session.commit()
        job_id = job.id

    bot = ScriptedBot({7101: ["forbidden"]})
    worker = OutboxWorker(pg_factory, bot, tmp_path)
    assert not await worker._deliver_one(job_id)
    assert not await worker._deliver_one(job_id)
    assert bot.calls == Counter({7101: 1})
    async with pg_factory() as session:
        job = await session.get(OutboxMessage, job_id)
        delivery = await session.scalar(
            select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == job_id)
        )
        assert job and job.status == "DEAD" and job.next_attempt_at is None
        assert delivery and delivery.status == "DEAD" and delivery.next_attempt_at is None


async def test_outbox_reservation_deduplicates_and_batch_isolates_blocked_job(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 7201)
        deliverable = await make_clan(session, "#P0LYQ2", owner)
        orphan_owner = await make_user(session, 7202)
        blocked = await make_clan(session, "#Q8G", orphan_owner)
        await session.execute(ClanAdmin.__table__.delete().where(ClanAdmin.clan_id == blocked.id))
        first = await OutboxService(session).reserve(
            deliverable.id, "TEST_MESSAGE", "dedupe:key", {"text": "one"}
        )
        duplicate = await OutboxService(session).reserve(
            deliverable.id, "TEST_MESSAGE", "dedupe:key", {"text": "two"}
        )
        blocked_job = await OutboxService(session).reserve(
            blocked.id, "TEST_MESSAGE", "blocked:key", {"text": "blocked"}
        )
        assert first and blocked_job and duplicate is None
        await session.commit()

    bot = ScriptedBot({7201: ["ok"]})
    completed = await OutboxWorker(pg_factory, bot, tmp_path).deliver_pending()
    assert completed == 1 and bot.calls == Counter({7201: 1})
    async with pg_factory() as session:
        assert (await session.get(OutboxMessage, blocked_job.id)).status == "BLOCKED"


async def test_network_and_unknown_telegram_failures_have_bounded_retries(pg_factory, tmp_path):
    async with pg_factory() as session:
        owner = await make_user(session, 7301)
        clan = await make_clan(session, "#P0LYQ2", owner)
        network_job = await OutboxService(session).reserve(
            clan.id, "TEST_MESSAGE", "network:key", {"text": "network"}
        )
        unknown_job = await OutboxService(session).reserve(
            clan.id, "TEST_MESSAGE", "unknown:key", {"text": "unknown"}
        )
        assert network_job and unknown_job
        await session.commit()

    network_bot = ScriptedBot({7301: ["network", "ok"]})
    worker = OutboxWorker(pg_factory, network_bot, tmp_path)
    assert not await worker._deliver_one(network_job.id)
    async with pg_factory() as session:
        job = await session.get(OutboxMessage, network_job.id)
        delivery = await session.scalar(
            select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == network_job.id)
        )
        assert job and delivery and delivery.status == "FAILED_RETRYABLE"
        job.next_attempt_at = delivery.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    assert await worker._deliver_one(network_job.id)

    unknown_bot = ScriptedBot({7301: ["unknown"]})
    unknown_worker = OutboxWorker(pg_factory, unknown_bot, tmp_path)
    async with pg_factory() as session:
        delivery = OutboxDelivery(
            outbox_message_id=unknown_job.id,
            telegram_chat_id=7301,
            recipient_type="ADMIN_DM",
            admin_user_id=owner.id,
            status="PENDING",
            attempts=4,
            next_attempt_at=datetime.now(UTC),
        )
        session.add(delivery)
        await session.commit()
    assert not await unknown_worker._deliver_one(unknown_job.id)
    async with pg_factory() as session:
        delivery = await session.scalar(
            select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == unknown_job.id)
        )
        assert delivery and delivery.status == "DEAD" and delivery.attempts == 5


class HandlerMessage:
    def __init__(self, user_id: int, *, chat_type=ChatType.PRIVATE, chat_id: int = 1) -> None:
        self.from_user = SimpleNamespace(
            id=user_id, username=f"user{user_id}", full_name=f"User {user_id}"
        )
        self.chat = SimpleNamespace(type=chat_type, id=chat_id)
        self.answers: list[str] = []

    async def answer(self, text: str, **_kwargs) -> None:
        self.answers.append(text)


class HandlerCallback:
    def __init__(self, user_id: int, data: str) -> None:
        self.from_user = SimpleNamespace(
            id=user_id, username=f"user{user_id}", full_name=f"User {user_id}"
        )
        self.data = data
        self.message = None
        self.answers: list[str] = []

    async def answer(self, text: str | None = None, **_kwargs) -> None:
        self.answers.append(text or "")


class GroupPermissionBot:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed

    async def get_chat(self, _chat_id: int):
        return SimpleNamespace(
            permissions=SimpleNamespace(
                can_send_messages=self.allowed, can_send_documents=self.allowed
            )
        )

    async def get_me(self):
        return SimpleNamespace(id=999)

    async def get_chat_member(self, _chat_id: int, _bot_id: int):
        return SimpleNamespace(
            status=ChatMemberStatus.MEMBER,
            can_send_messages=self.allowed,
            can_send_documents=self.allowed,
        )


async def test_handler_authorization_buttons_and_group_permissions(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 8001, operator=True)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await session.commit()
        clan_id = clan.id

    dispatcher = Dispatcher()
    register_handlers(dispatcher, pg_factory, FakeClanClient(), {8001})
    callbacks = {item.callback.__name__: item.callback for item in router.message.handlers}
    query_callbacks = {
        item.callback.__name__: item.callback for item in router.callback_query.handlers
    }

    unauthorized = HandlerMessage(8999)
    await callbacks["status"](unauthorized)
    assert unauthorized.answers == ["Нет прав администратора."]

    async with pg_factory() as session:
        before = (
            await session.scalar(select(func.count()).select_from(OutboxMessage)),
            await session.scalar(select(func.count()).select_from(OutboxDelivery)),
        )
    read_only = HandlerCallback(8001, f"view:clans:{clan_id}")
    await query_callbacks["clan_view_callback"](read_only)
    async with pg_factory() as session:
        after = (
            await session.scalar(select(func.count()).select_from(OutboxMessage)),
            await session.scalar(select(func.count()).select_from(OutboxDelivery)),
        )
    assert before == after

    command = CommandObject(prefix="/", command="set_group", mention=None, args="#P0LYQ2")
    group_message = HandlerMessage(8001, chat_type=ChatType.GROUP, chat_id=-100123)
    await callbacks["set_group"](group_message, command, GroupPermissionBot(False))
    assert "нет прав" in group_message.answers[-1].lower()
    async with pg_factory() as session:
        assert (await session.get(Clan, clan_id)).notification_chat_id is None

    allowed_message = HandlerMessage(8001, chat_type=ChatType.SUPERGROUP, chat_id=-100123)
    await callbacks["set_group"](allowed_message, command, GroupPermissionBot(True))
    async with pg_factory() as session:
        assert (await session.get(Clan, clan_id)).notification_chat_id == -100123


async def test_status_uses_persisted_clash_health_without_live_api_calls(pg_factory):
    now = datetime.now(UTC)
    async with pg_factory() as session:
        owner = await make_user(session, 8101, operator=True)
        clan = await make_clan(session, "#P0LYQ2", owner)
        clan.last_api_attempt_at = now
        clan.last_normal_success_at = now - timedelta(minutes=10)
        clan.last_cwl_success_at = now - timedelta(minutes=20)
        clan.last_api_error_at = now - timedelta(minutes=1)
        clan.last_api_error_category = "ClashApiUnavailable"
        clan.last_api_error_summary = "Normal-war API request failed"
        await session.commit()

    service = BotApplicationService(pg_factory, FakeClanClient(), {8101})
    text = await service.status_screen(8101)
    assert "Clash API: DEGRADED" in text
    assert "attempt=" in text and "ClashApiUnavailable" in text
