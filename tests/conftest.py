from __future__ import annotations

import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


@pytest.fixture
async def pg_factory():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    engine = create_async_engine(url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tables = (
        "village_profile_budgets, "
        "village_verification_limits, village_verification_flows, village_links, village_accounts, village_users, "
        "audit_events, cwl_discoveries, outbox_deliveries, outbox_messages, "
        "cwl_excel_reports, cwl_attacks, cwl_war_members, cwl_wars, cwl_seasons, "
        "api_snapshots, excel_reports, notifications, recommendations, player_war_statistics, attacks, "
        "war_members, wars, players, clan_admins, clans, admin_users"
    )
    async with engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    try:
        yield factory
    finally:
        await engine.dispose()
