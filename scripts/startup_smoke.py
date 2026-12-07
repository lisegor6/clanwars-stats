"""Run inside the production image; fake transports, no real Telegram/Clash calls."""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiogram.methods import GetUpdates

import app.main as application


class Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def execute(self, statement):
        return None


class BotSession:
    def middleware(self, middleware):
        self.health = middleware

    async def close(self):
        pass


class Bot:
    def __init__(self, token):
        self.session = BotSession()

    async def get_me(self):
        return SimpleNamespace(id=123)


class Client:
    def __init__(self, *args):
        pass

    async def aclose(self):
        pass


class Scheduler:
    def __init__(self, **kwargs):
        self.jobs = {}

    def add_job(self, callback, trigger, **kwargs):
        assert kwargs["max_instances"] == 1
        self.jobs[kwargs["id"]] = callback

    def get_job(self, key):
        assert key in self.jobs
        return SimpleNamespace(modify=lambda **kwargs: None)

    def start(self):
        expected = {"clan-sync", "telegram-outbox"}
        if os.environ.get("VILLAGE_PROGRESS_ENABLED") == "true":
            expected |= {"personal-maintenance"}
            if os.environ.get("VILLAGE_PROFILE_SYNC_ENABLED", "true") == "true":
                expected |= {"personal-profile"}
        assert set(self.jobs) == expected

    def shutdown(self, **kwargs):
        pass


class Dispatcher:
    def include_router(self, router):
        assert router.name == "personal-village"

    async def start_polling(self, bot):
        async def request(bot, method):
            return []

        await bot.session.health(request, bot, GetUpdates())
        await asyncio.sleep(0.05)
        assert Path("/tmp/clanwars-ready").exists(), "Heartbeat did not observe successful polling"


async def smoke():
    with (
        patch.object(application, "Bot", Bot),
        patch.object(application, "Dispatcher", Dispatcher),
        patch.object(application, "ClashApiClient", Client),
        patch.object(application, "create_session_factory", lambda settings: Session),
        patch.object(application, "AsyncIOScheduler", Scheduler),
        patch.object(application, "register_handlers", lambda *args, **kwargs: None),
    ):
        await application.run()
    assert not Path("/tmp/clanwars-ready").exists(), "Readiness survives stopped process"
    print("production startup smoke: PASS (fake transports; not live e2e)")


asyncio.run(smoke())
