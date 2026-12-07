"""Actual Dispatcher/FSM/Telegram method transport against isolated PostgreSQL."""

import io
import json
import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.methods import AnswerCallbackQuery, DeleteMessage, SendMessage, SendPhoto
from aiogram.types import CallbackQuery, Message, Update, User
from PIL import Image
from test_telegram_release import RecordingSession
from test_village_ingestion import ACTOR, OTHER, accept, counts, sample

from app.village.facade import VillageFacade
from app.village.preferences import PreferencesService, validate_controls
from app.village.presentation import render_card, view_text
from app.village.router import BoundedDownload, callback_key, create_personal_router
from app.village.security import PersonalAccessDenied, PersonalCallbacks

pytest_plugins = ("test_village_ingestion",)
KEY = callback_key("123456789:test-placeholder-token")


class PersonalTransport(RecordingSession):
    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendPhoto):
            self.calls.append(method)
            return Message(
                message_id=2, date=datetime.now(UTC), chat={"id": 801, "type": "private"}
            ).as_(bot)
        return await super().make_request(bot, method, timeout)


@pytest.fixture
async def ui(workflow):
    imports, account, _clock = workflow
    recording = PersonalTransport()
    bot = Bot("123456789:test-placeholder-token", session=recording)
    dispatcher = Dispatcher()
    dispatcher.include_router(create_personal_router(imports.ownership, KEY))
    yield dispatcher, bot, recording, imports, account
    await bot.session.close()


def message(bot, text, *, actor=801, group=False):
    return Message(
        message_id=11,
        date=datetime.now(UTC),
        text=text,
        from_user={"id": actor, "is_bot": False, "first_name": "Игрок"},
        chat={"id": -1001 if group else actor, "type": "group" if group else "private"},
    ).as_(bot)


async def click(ui, data, *, actor=801, group=False):
    dispatcher, bot, _recording, _, _ = ui
    source = (
        message(bot, "", actor=actor, group=group)
        .model_copy(
            update={
                "from_user": User(id=bot.id, is_bot=True, first_name="Synthetic Bot"),
            }
        )
        .as_(bot)
    )
    query = CallbackQuery(
        id="synthetic-query",
        from_user={"id": actor, "is_bot": False, "first_name": "Игрок"},
        chat_instance="private",
        data=data,
        message=source,
    ).as_(bot)
    await dispatcher.feed_update(bot, Update(update_id=10, callback_query=query))


async def send(ui, text, *, actor=801, group=False):
    dispatcher, bot, _, _, _ = ui
    await dispatcher.feed_update(
        bot, Update(update_id=12, message=message(bot, text, actor=actor, group=group))
    )


@pytest.mark.parametrize(
    "action",
    [
        "view",
        "d0",
        "rerender",
        "hist",
        "unlink",
        "settings",
        "import",
        "cost",
        "time",
        "hall",
        "e0",
        "m05609000",
    ],
)
async def test_real_private_screens_read_only_and_signed(ui, pg_factory, action):
    _, _, recording, imports, account = ui
    await accept(imports, account, sample())
    before = await counts(pg_factory)
    data = PersonalCallbacks(KEY).issue(ACTOR, account, "h", action, int(time.time()))
    await click(ui, data)
    assert any(isinstance(c, AnswerCallbackQuery) for c in recording.calls)
    assert any(isinstance(c, (SendMessage, SendPhoto)) for c in recording.calls)
    assert not any(
        "временно недоступен" in c.text or "Операция недоступна" in c.text
        for c in recording.calls
        if isinstance(c, SendMessage)
    )
    assert await counts(pg_factory) == before
    for method in recording.calls:
        markup = getattr(method, "reply_markup", None)
        if markup:
            assert all(
                len(button.callback_data.encode()) <= 64
                for row in markup.inline_keyboard
                for button in row
            )


@pytest.mark.parametrize("actor,group", [(802, False), (801, True)])
async def test_foreign_or_group_cannot_read_ui(ui, actor, group):
    _, _, recording, _, account = ui
    data = PersonalCallbacks(KEY).issue(ACTOR, account, "h", "view", int(time.time()))
    await click(ui, data, actor=actor, group=group)
    assert not any(
        account.player_tag in c.text for c in recording.calls if isinstance(c, SendMessage)
    )
    assert not any(isinstance(c, SendPhoto) for c in recording.calls)


async def test_fsm_upload_preview_restart_confirm_and_idempotency(ui, pg_factory):
    _, _, recording, imports, account = ui
    await click(ui, PersonalCallbacks(KEY).issue(ACTOR, account, "h", "import", int(time.time())))
    await send(ui, sample())
    assert await counts(pg_factory) == [0, 0, 0, 0, 0, 0]
    preview_message = next(
        c for c in reversed(recording.calls) if isinstance(c, SendMessage) and c.reply_markup
    )
    confirm = preview_message.reply_markup.inline_keyboard[0][0].callback_data
    fresh = Dispatcher()
    fresh.include_router(create_personal_router(imports.ownership, KEY))
    restarted = (fresh, ui[1], recording, imports, account)
    await click(restarted, confirm)
    after = await counts(pg_factory)
    assert after[:2] == [1, 4]
    await click(restarted, confirm)
    assert await counts(pg_factory) == after


async def test_link_code_never_persisted_in_fsm(ui):
    dispatcher, bot, recording, _imports, _ = ui
    await click(ui, "vp:link")
    await send(ui, "#P0LYQ2")
    context = dispatcher.fsm.get_context(bot=bot, chat_id=801, user_id=801)
    assert set(await context.get_data()) == {"nonce"}
    await send(ui, "synthetic-proof")
    assert await context.get_data() == {}
    assert any(isinstance(c, DeleteMessage) for c in recording.calls)
    assert not any(
        "synthetic-proof" in c.text for c in recording.calls if isinstance(c, SendMessage)
    )


async def test_ordinary_entry_and_calendar_owner_only(ui, pg_factory):
    _, _, recording, imports, account = ui
    await send(ui, "/progress")
    assert "Прокачка" in recording.calls[-1].text
    await click(ui, PersonalCallbacks(KEY).issue(ACTOR, account, "h", "tz1", int(time.time())))
    async with VillageFacade(imports.ownership).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        assert json.loads(view.settings_json)["calendar"]["timezone"] == "UTC"
    with pytest.raises(PersonalAccessDenied):
        await PreferencesService(imports.ownership).save_timezone(
            OTHER, account.link_id, account.generation, "UTC"
        )


@pytest.mark.parametrize("value", [True, "not/a/zone", 20, None, ""])
def test_invalid_calendar_preferences(value):
    with pytest.raises(ValueError):
        validate_controls({"timezone": value})


async def test_real_png_and_text_use_same_observation(workflow):
    imports, account, _ = workflow
    await accept(imports, account, sample(timestamp=None))
    async with VillageFacade(imports.ownership).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        png = render_card(view)
        assert "дата игрового снимка неизвестна" in view_text(view)
        with Image.open(io.BytesIO(png)) as image:
            assert image.format == "PNG" and image.width == 1080 and 360 <= image.height <= 1600
        assert view.exact_percent is None and view.full is None
        assert any(s.section == "equipment" and "90000061" in s.records_json for s in view.sections)


async def test_card_all_sections_controls_profile_and_warnings_not_clipped(workflow):
    from app.village.facade import REQUIRED, ObservedSection

    imports, account, clock = workflow
    async with VillageFacade(imports.ownership).view(
        ACTOR, account.link_id, account.generation, "home"
    ) as view:
        current = replace(
            view,
            profile_json=json.dumps({"name": "Synthetic " * 12}),
            profile_checked_at=clock[0],
            profile_error="UNAVAILABLE",
            settings_json=json.dumps(
                {
                    "progress_controls": {
                        "version": 1,
                        "home_builders": 6,
                        "builder_builders": 3,
                        "timezone": "America/Argentina/Buenos_Aires",
                    }
                }
            ),
            sections=tuple(
                ObservedSection(section, 1, clock[0], clock[0], "[]", False)
                for section in REQUIRED["home"]
            ),
            warnings=view.warnings
            + tuple("Данные этого раздела требуют уточнения. " * 3 for _ in range(8)),
        )
        with Image.open(io.BytesIO(render_card(current))) as image:
            assert image.width == 1080 and 360 <= image.height <= 4096
        assert "Качество данных" in view_text(current)
        assert f"Предупреждений: {len(current.warnings)}" in view_text(current)


def test_download_stream_enforces_actual_bytes():
    from app.village.export import MAX_BYTES, InvalidVillageExport

    stream = BoundedDownload()
    stream.write(b"a" * MAX_BYTES)
    with pytest.raises(InvalidVillageExport):
        stream.write(b"b")


async def test_detail_month_and_hall_pagination(ui):
    from datetime import timedelta

    _, _, recording, imports, account = ui
    now = imports.ownership.clock()
    # Keep source dates in October, and within the synthetic received clock.
    imports.ownership.clock = lambda: now + timedelta(days=2)
    buildings = [{"data": 1000001, "lvl": 3}] + [{"data": 1000000, "lvl": i} for i in range(1, 21)]
    for i in range(28):
        await accept(
            imports,
            account,
            sample(level=i + 1, at=now + timedelta(minutes=i), buildings=buildings),
        )
    signed = PersonalCallbacks(KEY)
    for action in ("d0", "d1", "hist", "m05610001", "e0", "e1", "d999", "m05701000"):
        await click(ui, signed.issue(ACTOR, account, "h", action, int(time.time())))
    assert any("Объекты 2/" in c.text for c in recording.calls if isinstance(c, SendMessage))
    assert any("Этапы TH/BH" in c.text for c in recording.calls if isinstance(c, SendMessage))
    assert any(
        "Операция недоступна" in c.text for c in recording.calls if isinstance(c, SendMessage)
    )


async def test_preview_cancel_identity_and_revoked_callback(ui, pg_factory):
    _, _, recording, _imports, account = ui
    await click(ui, PersonalCallbacks(KEY).issue(ACTOR, account, "h", "import", int(time.time())))
    await send(ui, sample(tag=None, timestamp=None))
    prompt = next(
        c for c in reversed(recording.calls) if isinstance(c, SendMessage) and c.reply_markup
    )
    data = prompt.reply_markup.inline_keyboard[0][0].callback_data
    nonce = data.split(":")[-1]
    await click(ui, "vpi:n:" + nonce)
    assert await counts(pg_factory) == [0, 0, 0, 0, 0, 0]
    await click(ui, "vpi:c:" + nonce)
    await click(ui, data)
    assert await counts(pg_factory) == [0, 0, 0, 0, 0, 0]
    old = PersonalCallbacks(KEY).issue(ACTOR, account, "h", "view", int(time.time()))
    await click(ui, PersonalCallbacks(KEY).issue(ACTOR, account, "h", "remove", int(time.time())))
    recording.calls.clear()
    await click(ui, old)
    assert not any(
        account.player_tag in c.text for c in recording.calls if isinstance(c, SendMessage)
    )


async def test_bad_flows_cancel_and_renderer_fallback(ui, monkeypatch):
    import app.village.router as module

    _, _, recording, imports, account = ui
    await send(ui, "/progress", group=True)
    await send(ui, "/cancel_progress", group=True)
    await send(ui, "/cancel_progress")
    await click(ui, "vp:accounts:1")
    await click(ui, "vp:accounts:bad")
    await click(ui, "vp:link")
    await send(ui, "invalid-tag")
    await send(ui, "#P0LYQ2")

    class DenyVerifier:
        async def verify(self, tag, token):
            return False

    imports.ownership.verifier = DenyVerifier()
    await send(ui, "invalid-proof")
    await click(ui, "vp1:")
    await click(ui, "vpi:bad:nonce")

    def fail_render(view):
        raise OSError("synthetic missing font")

    monkeypatch.setattr(module, "render_card", fail_render)
    await accept(imports, account, sample())
    await click(ui, PersonalCallbacks(KEY).issue(ACTOR, account, "h", "rerender", int(time.time())))
    assert not any(isinstance(c, SendPhoto) for c in recording.calls)
    assert "Прогресс известной части" in recording.calls[-1].text
    await click(ui, PersonalCallbacks(KEY).issue(ACTOR, account, "h", "settings", int(time.time())))
    await send(ui, "[]")
    await send(ui, "x" * 2049)
    assert "Расчёты стоимости и сроков удалены" in recording.calls[-1].text
    await click(ui, PersonalCallbacks(KEY).issue(ACTOR, account, "h", "import", int(time.time())))
    await send(ui, "not-json")
    assert "Импорт отклонён" in recording.calls[-1].text


async def test_database_error_is_sanitized(ui, monkeypatch, caplog):
    from sqlalchemy.exc import SQLAlchemyError

    _, _, recording, imports, _ = ui

    async def fail(*args):
        raise SQLAlchemyError("private-export-marker")

    monkeypatch.setattr(imports.ownership, "account_list", fail)
    # Use cleanup failure in the matched cancel handler; account_list is async-contextmanager.
    monkeypatch.setattr(imports.ownership, "cancel", fail)
    await send(ui, "/cancel_progress")
    assert "private-export-marker" not in caplog.text
    assert "временно недоступен" in recording.calls[-1].text
