"""New user workflows, including real callback edit transport and PostgreSQL."""

import time
from datetime import timedelta

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, SendPhoto
from test_village_ingestion import ACTOR, NOW, OTHER, accept, counts, sample
from test_village_ui import KEY, click, message, send

from app.village.models import VillageLink
from app.village.preferences import controls, validate_controls
from app.village.router import screen
from app.village.security import PersonalAccessDenied, PersonalCallbacks
from app.village.snapshots import SnapshotService

pytest_plugins = ("test_village_ui",)


def signed(account, action, side="h"):
    return PersonalCallbacks(KEY).issue(ACTOR, account, side, action, int(time.time()))


async def test_snapshot_picker_selected_fact_and_card_readonly(ui, pg_factory):
    _, _, recording, imports, account = ui
    first = (await accept(imports, account, sample(at=NOW - timedelta(days=2))))[1]
    await accept(imports, account, sample(level=4))
    before = await counts(pg_factory)
    await click(ui, signed(account, "s0"))
    picker = recording.calls[-1]
    assert "не заменяет" in picker.text and first.observation_id in [
        int(b.callback_data.split(":")[3][1:])
        for row in picker.reply_markup.inline_keyboard
        for b in row
        if ":x" in b.callback_data
    ]
    await click(ui, signed(account, f"x{first.observation_id}"))
    # Dates in account screens use the owner's configured zone and explicit
    # offset, not the old unlocalized UTC string. Other readonly checks remain.
    assert "2026-09-29T03:00:00+03:00" in recording.calls[-1].text
    assert "2026-09-29T00:00:00+00:00" not in recording.calls[-1].text
    assert "не автоматически самое новое" in recording.calls[-1].text
    await click(ui, signed(account, f"k{first.observation_id}", "b"))
    assert isinstance(recording.calls[-1], SendPhoto)
    assert await counts(pg_factory) == before
    assert sum(isinstance(c, AnswerCallbackQuery) for c in recording.calls) == 3
    await click(ui, signed(account, "x999999"))
    assert recording.calls[-1].text == "Наблюдение недоступно."


async def test_picker_pagination_and_scope(ui, pg_factory):
    _, _, _, imports, account = ui
    for i in range(12):
        await accept(imports, account, sample(at=NOW - timedelta(days=i)))
    service = SnapshotService(imports.ownership)
    before = await counts(pg_factory)
    async with service.choices(ACTOR, account.link_id, account.generation) as page:
        assert len(page.items) == 10 and page.has_more
    async with service.choices(ACTOR, account.link_id, account.generation, 1) as page:
        assert len(page.items) == 2 and not page.has_more
    with pytest.raises(PersonalAccessDenied):
        async with service.choices(OTHER, account.link_id, account.generation):
            pytest.fail("Foreign picker")
    for invalid in (-1, True, 1000):
        with pytest.raises(ValueError):
            async with service.choices(ACTOR, account.link_id, account.generation, invalid):
                pytest.fail("Invalid page")
    assert await counts(pg_factory) == before


async def test_retired_parameters_never_write_game_or_preferences(ui, pg_factory):
    _, _, recording, _, account = ui
    before = await counts(pg_factory)
    for action in ("params", "ph6", "pb3", "psave", "rates", "cost", "time"):
        await click(ui, signed(account, action))
        assert "удалены" in recording.calls[-1].text
    async with pg_factory() as session:
        assert (await session.get(VillageLink, account.link_id)).preferences == {}
    assert await counts(pg_factory) == before


async def test_timezone_buttons_change_only_calendar(ui, pg_factory):
    _, _, recording, _, account = ui
    before = await counts(pg_factory)
    await click(ui, signed(account, "tz"))
    async with pg_factory() as session:
        assert (await session.get(VillageLink, account.link_id)).preferences == {}
    await click(ui, signed(account, "tz1"))
    async with pg_factory() as session:
        assert controls((await session.get(VillageLink, account.link_id)).preferences) == {
            "timezone": "UTC"
        }
    assert await counts(pg_factory) == before
    await send(ui, "/link_player")
    assert "тег игрока" in recording.calls[-1].text
    await send(ui, "/unlink_player")
    assert "Подтвердить отвязку" in recording.calls[-1].text


@pytest.mark.parametrize("value", [True, 0, 65, "not/a/zone"])
def test_calendar_controls_reject_non_timezone_inputs(value):
    assert controls({}) == {"timezone": "Europe/Minsk"}
    with pytest.raises(ValueError):
        validate_controls({"timezone": value})


async def test_bot_text_screen_edit_not_new_messages_and_error_policy(ui):
    _, bot, recording, _, _ = ui
    source = message(bot, "Old").model_copy(update={"from_user": bot_me(bot)}).as_(bot)
    from app.village.router import keyboard

    markup = keyboard([[("Menu", "vp:accounts")]])
    await screen(source, "New <plain>", markup)
    assert (
        isinstance(recording.calls[-1], EditMessageText) and recording.calls[-1].parse_mode is None
    )
    assert not any(isinstance(c, SendMessage) for c in recording.calls)
    recording.edit_error = TelegramBadRequest(
        method=EditMessageText(text="x", chat_id=801, message_id=1),
        message="message is not modified",
    )
    await screen(source, "New", markup)
    assert not any(isinstance(c, SendMessage) for c in recording.calls)
    recording.edit_error = TelegramBadRequest(
        method=EditMessageText(text="x", chat_id=801, message_id=1),
        message="message to edit not found",
    )
    await screen(source, "New", markup)
    assert isinstance(recording.calls[-1], SendMessage)
    recording.edit_error = TelegramRetryAfter(
        method=EditMessageText(text="x", chat_id=801, message_id=1), message="slow", retry_after=60
    )
    with pytest.raises(TelegramRetryAfter):
        await screen(source, "New", markup)


def bot_me(bot):
    from aiogram.types import User

    return User(id=bot.id, is_bot=True, first_name="Synthetic bot")


async def test_actual_enabled_api_refresh_is_queued_and_all_views_no_http(ui, pg_factory):
    from aiogram import Dispatcher
    from test_village_profile import FakeClient, encoded

    from app.village.models import VillageProfileJob
    from app.village.profile_sync import ProfileSync
    from app.village.router import create_personal_router

    _, bot, recording, imports, account = ui
    client = FakeClient()
    client.data = encoded(
        troops=[
            {"name": f"Synthetic unit {n}", "level": 2, "village": "home", "maxLevel": 99}
            for n in range(15)
        ]
    )
    sync = ProfileSync(imports.ownership, client)
    dispatcher = Dispatcher()
    dispatcher.include_router(create_personal_router(imports.ownership, KEY, sync))
    enabled = (dispatcher, bot, recording, imports, account)
    await click(enabled, signed(account, "api"))
    assert "поставлено" in recording.calls[-1].text and not client.calls
    async with pg_factory() as session:
        assert (await session.get(VillageProfileJob, account.link_id)).status == "PENDING"
    await sync.run()
    before = await counts(pg_factory)
    for action in ("a0", "a1", "view", "rerender"):
        await click(enabled, signed(account, action))
    assert len(client.calls) == 1 and await counts(pg_factory) == before
    assert any("Synthetic unit" in c.text for c in recording.calls if isinstance(c, SendMessage))
    assert not any("уровень 99" in c.text for c in recording.calls if isinstance(c, SendMessage))
    await click(enabled, signed(account, "api"))
    assert "ограничение" in recording.calls[-1].text
    await click(enabled, signed(account, "a999"))
    assert "Операция недоступна" in recording.calls[-1].text


def test_calendar_reads_archived_timezone_but_not_old_builder_scenarios():
    assert controls({"progress": {"home_builders": 4, "cost_discount": 20, "timezone": "UTC"}}) == {
        "timezone": "UTC"
    }
    assert controls({"calendar": {"timezone": "missing"}}) == {"timezone": "Europe/Minsk"}


async def test_current_calendar_foreign_write_rejected(ui, pg_factory):
    from app.village.preferences import PreferencesService

    _, _, _, imports, account = ui
    service = PreferencesService(imports.ownership)
    with pytest.raises(PersonalAccessDenied):
        await service.save_timezone(OTHER, account.link_id, account.generation, "UTC")
    await service.save_timezone(ACTOR, account.link_id, account.generation, "UTC")
    async with pg_factory() as session:
        assert controls((await session.get(VillageLink, account.link_id)).preferences) == {
            "timezone": "UTC"
        }
