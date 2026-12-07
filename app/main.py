from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramAPIError
from apscheduler.schedulers.asyncio import AsyncIOScheduler  # type: ignore[import-untyped]
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.clash_client import ClashApiClient
from app.bot.attention import create_attention_router
from app.bot.handlers import register_handlers
from app.bot.polling_health import PollingHealth
from app.bot.ui import install_ui
from app.config import Settings
from app.db import create_session_factory
from app.logging_setup import configure_logging
from app.services.attention_service import AttentionService
from app.services.bot_application_service import BotApplicationService
from app.services.tracker import Tracker
from app.village.catalogue import load_packaged
from app.village.ingestion import ImportService
from app.village.maintenance import PersonalMaintenance
from app.village.ownership import OwnershipService
from app.village.profile import PlayerProfileClient
from app.village.profile_sync import ProfileSync
from app.village.router import callback_key, create_personal_router
from app.village.security import PersonalCallbacks
from app.village.verification import PlayerTokenVerifier


async def run() -> None:
    settings = Settings()  # type: ignore[call-arg]  # Values are loaded from the environment.
    configure_logging(settings.log_level)
    settings.reports_dir.mkdir(parents=True, exist_ok=True)
    factory = create_session_factory(settings)
    client = ClashApiClient(
        settings.coc_api_token, settings.coc_api_base_url, settings.http_timeout_seconds
    )
    bot = Bot(settings.telegram_bot_token)
    polling_health = PollingHealth()
    bot.session.middleware(polling_health)
    dispatcher = Dispatcher()
    install_ui(
        bot,
        dispatcher,
        BotApplicationService(factory, client, settings.bootstrap_admin_ids),
        personal_enabled=settings.village_progress_enabled,
    )
    dispatcher.include_router(
        create_attention_router(
            AttentionService(
                factory,
                PersonalCallbacks(callback_key(settings.telegram_bot_token))
                if settings.village_progress_enabled
                else None,
                profile_enabled=settings.village_profile_sync_enabled,
                profile_interval=settings.village_profile_interval_seconds,
            )
        )
    )
    verifier = None
    personal_maintenance = None
    profile_client = None
    profile_sync = None
    tracker = Tracker(factory, client, settings.reports_dir, bot)
    if settings.village_progress_enabled:
        verifier = PlayerTokenVerifier(settings.coc_api_token)
        ownership = OwnershipService(factory, verifier)
        catalogue = load_packaged()
        if getattr(settings, "village_profile_sync_enabled", True):
            profile_client = PlayerProfileClient(settings.coc_api_token)
            profile_sync = ProfileSync(
                ownership,
                profile_client,
                interval_seconds=getattr(settings, "village_profile_interval_seconds", 21600),
                busy=lambda: tracker._sync_lock.locked(),
                catalogue=catalogue,
            )
        dispatcher.include_router(
            create_personal_router(
                ownership, callback_key(settings.telegram_bot_token), profile_sync, catalogue
            )
        )
        personal_maintenance = PersonalMaintenance(
            ImportService(ownership, catalogue), busy=lambda: tracker._sync_lock.locked()
        )
    register_handlers(
        dispatcher,
        factory,
        client,
        settings.bootstrap_admin_ids,
        personal_enabled=settings.village_progress_enabled,
    )
    scheduler = AsyncIOScheduler(timezone="UTC")
    if profile_sync is not None:
        scheduler.add_job(
            profile_sync.run,
            "interval",
            seconds=60,
            id="personal-profile",
            max_instances=1,
            coalesce=True,
        )
    if personal_maintenance is not None:
        scheduler.add_job(
            personal_maintenance.run,
            "interval",
            seconds=60,
            id="personal-maintenance",
            max_instances=1,
            coalesce=True,
        )
    scheduler.add_job(
        tracker.sync_all, "interval", seconds=30, id="clan-sync", max_instances=1, coalesce=True
    )
    scheduler.add_job(
        tracker.deliver_outbox,
        "interval",
        seconds=15,
        id="telegram-outbox",
        max_instances=1,
        coalesce=True,
    )
    readiness = Path("/tmp/clanwars-ready")
    readiness.unlink(missing_ok=True)
    async with factory() as session:
        await session.execute(text("SELECT 1"))
    await bot.get_me()
    scheduler.get_job("clan-sync").modify(next_run_time=datetime.now(UTC))
    scheduler.start()

    async def heartbeat() -> None:
        while True:
            try:
                async with asyncio.timeout(10):
                    async with factory() as session:
                        await session.execute(text("SELECT 1"))
                    await bot.get_me()
            except (OSError, TimeoutError, RuntimeError, TelegramAPIError, SQLAlchemyError):
                readiness.unlink(missing_ok=True)
            else:
                if polling_health.alive():
                    readiness.touch()
                else:
                    readiness.unlink(missing_ok=True)
            await asyncio.sleep(15)

    heartbeat_task = asyncio.create_task(heartbeat())
    try:
        await dispatcher.start_polling(bot)
    finally:
        heartbeat_task.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat_task
        readiness.unlink(missing_ok=True)
        scheduler.shutdown(wait=False)
        await client.aclose()
        if verifier is not None:
            await verifier.aclose()
        if profile_client is not None:
            await profile_client.aclose()
        await bot.session.close()


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        asyncio.run(run())
