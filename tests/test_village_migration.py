"""Real populated 07→08 upgrade; only disposable databases are created/dropped."""

from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
from test_populated_upgrades import migrate


@pytest.mark.integration
async def test_populated_07_upgrade_preserves_every_existing_table_and_metadata():
    original = os.getenv("TEST_DATABASE_URL")
    if not original:
        pytest.skip("TEST_DATABASE_URL required")
    parts = urlsplit(original.replace("postgresql+asyncpg://", "postgresql://"))
    name = "cw_village_upgrade_" + uuid.uuid4().hex
    admin = await asyncpg.connect(urlunsplit(parts))
    connection = None
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
        url = urlunsplit(parts._replace(path="/" + name))
        migration_url = url.replace("postgresql://", "postgresql+asyncpg://")
        await migrate(migration_url, "20260930_07")
        connection = await asyncpg.connect(url)
        await connection.execute("""
            INSERT INTO admin_users(id,telegram_user_id,is_active,is_global_operator)
              VALUES(1,1001,true,true),(2,1002,false,false);
            INSERT INTO clans(id,clan_tag,clan_name,settings,owner_admin_user_id)
              VALUES(1,'#P0LYQ2','Synthetic preserved clan','{"timezone":"Europe/Minsk"}',1);
            INSERT INTO clan_admins(clan_id,admin_user_id) VALUES(1,1);
            INSERT INTO players(id,player_tag,current_name) VALUES(1,'#Q2L0Y','Synthetic player');
            INSERT INTO wars(id,clan_id,external_war_id,clan_tag,clan_name,opponent_tag,
              opponent_name,team_size,expected_attacks,state,data_completeness)
              VALUES(1,1,'synthetic-history','#P0LYQ2','Synthetic clan','#Q2L0Y','Opponent',15,2,'warEnded','PARTIAL');
            INSERT INTO outbox_messages(id,clan_id,war_id,kind,idempotency_key,payload,status)
              VALUES(1,1,1,'TEST_MESSAGE','synthetic-frozen','{"text":"preserve"}','SENT');
        """)
        tables = await connection.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version' ORDER BY tablename"
        )
        before = {}
        for table in tables:
            table_name = table["tablename"]
            before[table_name] = await connection.fetch(
                f'SELECT to_jsonb(t)::text AS row FROM "{table_name}" t ORDER BY to_jsonb(t)::text'
            )
        await migrate(migration_url, "20261001_08")
        for table_name, rows in before.items():
            assert (
                await connection.fetch(
                    f'SELECT to_jsonb(t)::text AS row FROM "{table_name}" t ORDER BY to_jsonb(t)::text'
                )
                == rows
            )
        assert await connection.fetchval("SELECT version_num FROM alembic_version") == "20261001_08"
        assert await connection.fetchval("SELECT count(*) FROM village_users") == 0
        assert await connection.fetchval("SELECT count(*) FROM village_links") == 0
        # Preserve the original populated 07→08 assertions, then also verify 09.
        await connection.execute("""
            INSERT INTO village_users(telegram_user_id) VALUES(811);
            INSERT INTO village_accounts(id,player_tag) VALUES(1,'#P0LYQ2');
            INSERT INTO village_links(id,account_id,telegram_user_id,generation,linked_at,preferences)
              VALUES(1,1,811,'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','2026-10-01', '{"home_builders":6}');
        """)
        for table in ("village_users", "village_accounts", "village_links"):
            before[table] = await connection.fetch(
                f'SELECT to_jsonb(t)::text AS row FROM "{table}" t ORDER BY to_jsonb(t)::text'
            )
        await migrate(migration_url, "20261001_09")
        assert await connection.fetchval("SELECT version_num FROM alembic_version") == "20261001_09"
        for table_name, rows in before.items():
            assert (
                await connection.fetch(
                    f'SELECT to_jsonb(t)::text AS row FROM "{table_name}" t ORDER BY to_jsonb(t)::text'
                )
                == rows
            )
        await migrate(migration_url, "20261001_10")
        assert await connection.fetchval("SELECT version_num FROM alembic_version") == "20261001_10"
        for table_name, rows in before.items():
            assert (
                await connection.fetch(
                    f'SELECT to_jsonb(t)::text AS row FROM "{table_name}" t ORDER BY to_jsonb(t)::text'
                )
                == rows
            )
        await migrate(migration_url, "20261001_11")
        assert await connection.fetchval("SELECT version_num FROM alembic_version") == "20261001_11"
        await migrate(migration_url, "20261001_12")
        assert await connection.fetchval("SELECT version_num FROM alembic_version") == "20261001_12"
        await migrate(migration_url, "head")
        assert await connection.fetchval("SELECT version_num FROM alembic_version") == "20261002_14"
        for table_name, rows in before.items():
            assert (
                await connection.fetch(
                    f'SELECT to_jsonb(t)::text AS row FROM "{table_name}" t ORDER BY to_jsonb(t)::text'
                )
                == rows
            )
    finally:
        if connection:
            await connection.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}"')
        await admin.close()
