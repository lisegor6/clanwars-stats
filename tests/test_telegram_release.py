from datetime import UTC, datetime

import pytest
from aiogram import Bot, Dispatcher, Router
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import CommandObject
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import (
    CallbackQuery,
    Chat,
    ChatMemberAdministrator,
    ChatPermissions,
    Message,
    User,
)
from test_postgres_integration import FakeClanClient, HandlerMessage, make_clan, make_user
from test_release_regressions import complete_payload

from app.bot import handlers
from app.bot.inspection_views import render_text
from app.bot.keyboards import home_button
from app.bot.polling_health import PollingHealth
from app.models import Clan
from app.services.bot_application_service import BotApplicationService
from app.services.war_sync_service import WarPayloadSource, WarSyncService


class RecordingSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.edit_error = None

    async def close(self):
        pass

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, EditMessageText) and self.edit_error:
            raise self.edit_error
        if isinstance(method, (SendMessage, EditMessageText)):
            return Message(
                message_id=1,
                date=datetime.now(UTC),
                chat={"id": 92001, "type": "private"},
                text=method.text,
            ).as_(bot)
        return True

    async def stream_content(
        self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True
    ):
        yield b""


@pytest.fixture
async def transport(pg_factory, monkeypatch):
    router = Router()
    monkeypatch.setattr(handlers, "router", router)
    handlers.register_handlers(Dispatcher(), pg_factory, FakeClanClient(), {92001})
    async with pg_factory() as session:
        owner = await make_user(session, 92001, operator=True)
        clan = await make_clan(session, "#P0LYQ2", owner)
        war = await WarSyncService(session).sync_normal_war(
            clan, complete_payload(), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await session.commit()
        clan_id, war_id = clan.id, war.id
    recording = RecordingSession()
    bot = Bot("123456789:test-placeholder-token", session=recording)
    queries = {item.callback.__name__: item.callback for item in router.callback_query.handlers}
    commands = {item.callback.__name__: item.callback for item in router.message.handlers}
    yield bot, recording, queries, commands, clan_id, war_id
    await bot.session.close()


def callback(bot, data, *, actor=92001, message_id=1, chat_type="private"):
    return CallbackQuery(
        id="test-query",
        from_user={"id": actor, "is_bot": False, "first_name": "Owner"},
        chat_instance="test",
        data=data,
        message=Message(
            message_id=message_id,
            date=datetime.now(UTC),
            chat={"id": actor if chat_type == "private" else -1001, "type": chat_type},
        ).as_(bot),
    ).as_(bot)


@pytest.mark.parametrize(
    "section", ["clans", "war", "war_room", "cwl", "reports", "recommendations", "settings"]
)
async def test_real_callback_screens_edit_one_message(transport, section):
    bot, recording, queries, _, clan_id, _ = transport
    await queries["clan_view_callback"](callback(bot, f"view:{section}:{clan_id}"))
    assert sum(isinstance(method, EditMessageText) for method in recording.calls) == 1
    assert not any(isinstance(method, SendMessage) for method in recording.calls)
    assert isinstance(recording.calls[0], AnswerCallbackQuery)
    assert len(recording.calls[-1].text) <= 4096


@pytest.mark.parametrize(
    "data",
    [
        "view:war:bad",
        "view:nope:1",
        "pick:war:bad",
        "nav:bad",
        "nav:status:bad",
        "wr1:wrong",
        "wr1:1:1:1:all:0:0",
        "wr1:92001:1:1:nope:0:0",
        "cw1:92001:1:999:overview:0:0",
    ],
)
async def test_forged_or_invalid_callbacks_acknowledged_not_sent(transport, data):
    bot, recording, queries, _, _, _ = transport
    name = (
        "clan_view_callback"
        if data.startswith("view:")
        else "picker_page"
        if data.startswith("pick:")
        else "navigation_callback"
        if data.startswith("nav:")
        else "inspection_callback"
    )
    await queries[name](callback(bot, data))
    assert recording.calls and isinstance(recording.calls[0], AnswerCallbackQuery)
    assert sum(isinstance(method, AnswerCallbackQuery) for method in recording.calls) == 1
    assert not any(isinstance(method, SendMessage) for method in recording.calls)
    assert sum(isinstance(method, EditMessageText) for method in recording.calls) <= 1


@pytest.mark.parametrize("tab", ["all", "zero", "one", "remaining", "recent", "bad"])
async def test_inspection_tabs_refresh_debounce_and_private_scope(transport, tab):
    bot, recording, queries, _, clan_id, war_id = transport
    data = f"wr1:92001:{clan_id}:{war_id}:{tab}:0:0"
    await queries["inspection_callback"](callback(bot, data))
    await queries["inspection_callback"](callback(bot, data))
    assert sum(isinstance(method, EditMessageText) for method in recording.calls) == 1
    await queries["inspection_callback"](callback(bot, data, chat_type="group"))
    assert "личном" in recording.calls[-1].text


@pytest.mark.parametrize("error", ["not_modified", "deleted", "retry_after"])
async def test_edit_failures_do_not_create_message_storm(transport, error):
    bot, recording, queries, _, clan_id, _ = transport
    method = EditMessageText(chat_id=92001, message_id=1, text="test")
    recording.edit_error = (
        TelegramRetryAfter(method=method, message="flood", retry_after=10)
        if error == "retry_after"
        else TelegramBadRequest(
            method=method,
            message="message is not modified"
            if error == "not_modified"
            else "message to edit not found",
        )
    )
    await queries["clan_view_callback"](callback(bot, f"view:war_room:{clan_id}"))
    assert not any(isinstance(item, SendMessage) for item in recording.calls)


@pytest.mark.parametrize(
    "command_name,args",
    [
        ("war", None),
        ("war", "#P0LYQ2"),
        ("clan_info", None),
        ("clan_info", "#P0LYQ2"),
        ("settings", None),
        ("settings", "#P0LYQ2"),
        ("inspection_command", None),
        ("inspection_command", "#P0LYQ2"),
    ],
)
async def test_existing_command_shortcuts_and_picker(transport, command_name, args):
    _, _, _, commands, _, _ = transport
    message = HandlerMessage(92001)
    command = CommandObject(
        prefix="/",
        command="war_room"
        if command_name == "inspection_command"
        else "clan"
        if command_name == "clan_info"
        else command_name,
        args=args,
    )
    await commands[command_name](message, command)
    assert message.answers


async def test_callback_acknowledged_before_authorization_read(transport, monkeypatch):
    bot, recording, queries, _, clan_id, _ = transport
    original = BotApplicationService.can_access

    async def checked_read(self, actor, target):
        assert recording.calls and isinstance(recording.calls[0], AnswerCallbackQuery)
        return await original(self, actor, target)

    monkeypatch.setattr(BotApplicationService, "can_access", checked_read)
    await queries["clan_view_callback"](callback(bot, f"view:reports:{clan_id}"))
    assert sum(isinstance(method, AnswerCallbackQuery) for method in recording.calls) == 1


async def test_application_setting_validation_audit_and_preparation_counts(pg_factory):
    async with pg_factory() as session:
        owner = await make_user(session, 93001, operator=True)
        clan = await make_clan(session, "#P0LYQ2", owner)
        await WarSyncService(session).sync_normal_war(
            clan, complete_payload(), source=WarPayloadSource.NORMAL_CURRENT_WAR
        )
        await session.commit()
        clan_id = clan.id
    application = BotApplicationService(pg_factory, FakeClanClient(), {93001})
    for field, value in (
        ("minimum_participating_wars", 1),
        ("polling_interval_seconds", 29),
        ("bad_attack_stars_threshold", 4),
        ("bad_attack_operator", "X"),
    ):
        with pytest.raises(ValueError):
            await application.update_setting(93001, "#P0LYQ2", field, value)
    assert await application.update_setting(93001, "#P0LYQ2", "polling_interval_seconds", 3600)
    assert await application.update_timezone(93001, "#P0LYQ2", "Europe/Minsk")
    assert await application.update_threshold(93001, "#P0LYQ2", "6h", False)
    assert await application.update_destination(93001, "#P0LYQ2", "group")
    assert "Участники: 1/1" in await application.war_screen(clan_id)
    assert "Оставшиеся" in await application.war_screen(clan_id)


async def test_polling_health_requires_successful_getupdates(monkeypatch):
    from types import SimpleNamespace

    from aiogram.methods import GetMe, GetUpdates

    from app.bot import polling_health

    # The original sentinel assertion depends on host uptime >60s. Keep all
    # assertions and freeze only this module's clock, not asyncio's global time.
    monkeypatch.setattr(polling_health, "time", SimpleNamespace(monotonic=lambda: 1000.0))

    health = PollingHealth()

    async def success(bot, method):
        return []

    await health(success, None, GetMe())
    assert not health.alive()
    await health(success, None, GetUpdates())
    assert health.alive()
    monkeypatch.setattr(health, "last_success", 0)
    assert not health.alive()


async def test_real_admin_bot_not_blocked_by_default_group_permissions(transport, pg_factory):
    _, _, _, commands, clan_id, _ = transport
    bot_user = User(id=999, is_bot=True, first_name="Bot")
    membership = ChatMemberAdministrator(
        user=bot_user,
        can_be_edited=False,
        is_anonymous=False,
        can_manage_chat=True,
        can_delete_messages=False,
        can_manage_video_chats=False,
        can_restrict_members=False,
        can_promote_members=False,
        can_change_info=False,
        can_invite_users=False,
        can_post_stories=False,
        can_edit_stories=False,
        can_delete_stories=False,
        can_send_welcome_messages=False,
    )

    class AdminBot:
        async def get_me(self):
            return bot_user

        async def get_chat(self, chat_id):
            return Chat(
                id=chat_id,
                type="supergroup",
                title="Test",
                permissions=ChatPermissions(can_send_messages=False, can_send_documents=False),
            )

        async def get_chat_member(self, chat_id, user_id):
            return membership

    message = HandlerMessage(92001, chat_type="supergroup", chat_id=-100777)
    await commands["set_group"](
        message, CommandObject(prefix="/", command="set_group", args="#P0LYQ2"), AdminBot()
    )
    async with pg_factory() as session:
        assert (await session.get(Clan, clan_id)).notification_chat_id == -100777


def test_legacy_text_pagination_preserves_all_rows():
    text = "\n".join(f"row-{index:04d} " + "🐉" * 100 for index in range(100))
    first = render_text(text, "nav:status", home_button())
    assert "Страница 1/" in first.text and len(first.text) < 4096
    last = render_text(text, "nav:status", home_button(), 10000)
    assert "row-0099" in last.text
