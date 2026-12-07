from types import SimpleNamespace

import pytest
from aiogram import Dispatcher, Router
from test_village_ui import message

from app.bot import handlers
from app.bot.keyboards import main_menu


@pytest.mark.parametrize("enabled", [False, True])
async def test_actual_runtime_registers_personal_workers_only_when_enabled(
    pg_factory, tmp_path, monkeypatch, enabled
):
    from app import main

    settings = SimpleNamespace(
        log_level="INFO",
        reports_dir=tmp_path,
        coc_api_token="synthetic-api",
        coc_api_base_url="https://api.clashofclans.com/v1",
        http_timeout_seconds=20,
        telegram_bot_token="123456789:test-placeholder-token",
        bootstrap_admin_ids=set(),
        village_progress_enabled=enabled,
    )
    monkeypatch.setattr(main, "Settings", lambda: settings)
    monkeypatch.setattr(main, "configure_logging", lambda value: None)
    monkeypatch.setattr(main, "create_session_factory", lambda value: pg_factory)
    events = []

    class Client:
        def __init__(self, *args):
            pass

        async def aclose(self):
            events.append("client-close")

    class Verifier:
        def __init__(self, *args):
            events.append("verifier-created")

        async def aclose(self):
            events.append("verifier-close")

    class Session:
        def middleware(self, item):
            pass

        async def close(self):
            events.append("bot-close")

    class Bot:
        def __init__(self, *args):
            self.session = Session()

        async def get_me(self):
            events.append("get-me")

    class Scheduler:
        def __init__(self, **kwargs):
            self.jobs = {}

        def add_job(self, func, *args, **kwargs):
            events.append(kwargs["id"])
            self.jobs[kwargs["id"]] = SimpleNamespace(modify=lambda **kwargs: None)

        def get_job(self, name):
            return self.jobs[name]

        def start(self):
            events.append("scheduler-start")

        def shutdown(self, **kwargs):
            events.append("scheduler-stop")

    class TestingDispatcher(Dispatcher):
        async def start_polling(self, bot):
            assert ("personal-village" in [r.name for r in self.sub_routers]) is enabled

    def military(dispatcher, *args, **kwargs):
        assert kwargs["personal_enabled"] is enabled
        dispatcher.include_router(Router(name="military"))

    monkeypatch.setattr(main, "ClashApiClient", Client)
    monkeypatch.setattr(main, "PlayerTokenVerifier", Verifier)
    monkeypatch.setattr(main, "Bot", Bot)
    monkeypatch.setattr(main, "Dispatcher", TestingDispatcher)
    monkeypatch.setattr(main, "register_handlers", military)
    monkeypatch.setattr(main, "AsyncIOScheduler", Scheduler)
    await main.run()
    assert "clan-sync" in events and "telegram-outbox" in events
    assert ("personal-maintenance" in events) is enabled
    assert ("verifier-created" in events) is enabled
    assert ("verifier-close" in events) is enabled
    assert events[-1] == "bot-close"


async def test_normal_private_start_menu_and_disabled_old_menu(pg_factory, monkeypatch):
    from aiogram import Bot
    from test_postgres_integration import FakeClanClient
    from test_telegram_release import RecordingSession

    transport = RecordingSession()
    bot = Bot("123456789:test-placeholder-token", session=transport)
    for enabled in (False, True):
        router = Router()
        monkeypatch.setattr(handlers, "router", router)
        handlers.register_handlers(
            Dispatcher(), pg_factory, FakeClanClient(), set(), personal_enabled=enabled
        )
        commands = {h.callback.__name__: h.callback for h in router.message.handlers}
        for command in ("start", "menu_command"):
            await commands[command](message(bot, "/start"))
            assert ("/progress" in transport.calls[-1].text) is enabled
    assert any(
        b.callback_data == "vp:accounts"
        for row in main_menu(personal=True).inline_keyboard
        for b in row
    )
    assert not any(
        b.callback_data == "vp:accounts" for row in main_menu().inline_keyboard for b in row
    )
    await bot.session.close()
