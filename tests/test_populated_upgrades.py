"""Disposable databases only: exercise real Alembic history, not create_all."""

from __future__ import annotations

import asyncio
import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_postgres_integration import FakeBot

from app.services.outbox_service import OutboxWorker


async def migrate(url: str, revision: str) -> None:
    environment = dict(os.environ, DATABASE_URL=url)
    process = await asyncio.create_subprocess_exec(
        "alembic",
        "upgrade",
        revision,
        env=environment,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    output, _ = await process.communicate()
    assert process.returncode == 0, output.decode()


@pytest.mark.parametrize("revision", ["20260927_01", "20260927_03", "20260928_05"])
async def test_populated_upgrade_recipient_repair_and_history(revision):
    original = os.getenv("TEST_DATABASE_URL")
    if not original:
        pytest.skip("TEST_DATABASE_URL required")
    parts = urlsplit(original.replace("postgresql+asyncpg://", "postgresql://"))
    # Unique validated identifier; never DROP the supplied test or production database.
    name = "cw_upgrade_" + uuid.uuid4().hex
    admin = await asyncpg.connect(urlunsplit(parts))
    await admin.execute(f'CREATE DATABASE "{name}"')
    url = urlunsplit(parts._replace(path="/" + name))
    connection = None
    try:
        await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), revision)
        connection = await asyncpg.connect(url)
        await connection.execute("""
            INSERT INTO admin_users(id,telegram_user_id) VALUES (1,1001),(2,1002);
            INSERT INTO clans(id,clan_tag,clan_name,settings,notification_chat_id)
              VALUES(1,'#P0LYQ2','Legacy','{"minimum_participating_wars":1,"notification_destination":"group"}',-100123);
            INSERT INTO clan_admins(clan_id,admin_user_id) VALUES(1,1);
            INSERT INTO wars(id,clan_id,external_war_id,clan_tag,clan_name,opponent_tag,
              opponent_name,team_size,expected_attacks,state,data_completeness)
              VALUES(1,1,'legacy','#P0LYQ2','Legacy','#Q2L0Y','Opponent',15,2,'inWar','PARTIAL');
        """)
        if revision == "20260927_01":
            await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), "20260927_03")
        # Legacy positive GROUP bypass reproduced on 05, absence of type on 03.
        await connection.execute("""
            INSERT INTO outbox_messages(id,clan_id,war_id,kind,idempotency_key,payload,status)
              VALUES(1,1,1,'TEST_MESSAGE','legacy-report','{"text":"stats"}','FAILED'),
                    (2,1,1,'WAR_REMINDER','legacy-reminder','{"notification_type":"6h"}','FAILED');
            INSERT INTO outbox_deliveries(outbox_message_id,telegram_chat_id,status,attempts)
              VALUES(1,1001,'FAILED',3),(1,1002,'PENDING',2),(1,9999,'PENDING',0),
                    (1,-100123,'PENDING',1),(1,1003,'SENT',4),
                    (1,1004,'DEAD',5),(1,1005,'CANCELLED',1),(2,1001,'FAILED',3);
        """)
        await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), "head")
        rows = {
            row["telegram_chat_id"]: row
            for row in await connection.fetch(
                "SELECT * FROM outbox_deliveries WHERE outbox_message_id=1"
            )
        }
        assert rows[1001]["recipient_type"] == "ADMIN_DM"
        assert rows[1001]["status"] == "FAILED_RETRYABLE"
        assert rows[1001]["attempts"] == 3 and rows[1001]["next_attempt_at"]
        assert rows[1002]["recipient_type"] == "ADMIN_DM"
        assert rows[1002]["status"] == rows[9999]["status"] == "CANCELLED"
        assert rows[-100123]["recipient_type"] == "GROUP"
        assert rows[-100123]["status"] == "PENDING"
        assert [rows[key]["status"] for key in (1003, 1004, 1005)] == ["SENT", "DEAD", "CANCELLED"]
        assert (
            await connection.fetchval("SELECT status FROM outbox_messages WHERE id=2") == "EXPIRED"
        )
        assert (
            await connection.fetchval(
                "SELECT status FROM outbox_deliveries WHERE outbox_message_id=2"
            )
            == "EXPIRED"
        )
        assert await connection.fetchval("SELECT count(*) FROM clan_admins") == 1
        before = await connection.fetch("SELECT * FROM outbox_deliveries ORDER BY id")
        await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), "head")
        assert await connection.fetch("SELECT * FROM outbox_deliveries ORDER BY id") == before
        engine = create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))
        try:
            bot = FakeBot()
            from pathlib import Path

            worker = OutboxWorker(
                async_sessionmaker(engine, expire_on_commit=False),
                bot,
                Path("/tmp/upgrade-reports"),
            )
            await worker.deliver_pending()
            assert sorted(bot.messages) == [-100123, 1001]
            await worker.deliver_pending()
            assert sorted(bot.messages) == [-100123, 1001]
        finally:
            await engine.dispose()
    finally:
        if connection:
            await connection.close()
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


@pytest.mark.parametrize("revision", ["20260927_01", "20260927_03", "20260928_05", "20260930_06"])
async def test_real_report_and_partial_cwl_upgrade(revision, tmp_path):
    import hashlib
    import json
    from datetime import UTC, datetime

    from openpyxl import Workbook, load_workbook

    original = os.getenv("TEST_DATABASE_URL")
    assert original, "Only disposable verification environment is supported"
    parts = urlsplit(original.replace("postgresql+asyncpg://", "postgresql://"))
    name = "cw_upgrade_" + uuid.uuid4().hex
    admin = await asyncpg.connect(urlunsplit(parts))
    await admin.execute(f'CREATE DATABASE "{name}"')
    url = urlunsplit(parts._replace(path="/" + name))
    connection = None
    try:
        await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), revision)
        connection = await asyncpg.connect(url)
        workbook = Workbook()
        workbook.active.append(["Legacy workbook retained"])
        path = tmp_path / "legacy.xlsx"
        workbook.save(path)
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        await connection.execute("""
            INSERT INTO admin_users(id,telegram_user_id) VALUES(1,1001);
            INSERT INTO clans(id,clan_tag,clan_name,settings) VALUES(1,'#P0LYQ2','Legacy','{}');
            INSERT INTO clan_admins(clan_id,admin_user_id) VALUES(1,1);
            INSERT INTO wars(id,clan_id,external_war_id,clan_tag,clan_name,opponent_tag,
              opponent_name,team_size,expected_attacks,state,data_completeness)
              VALUES(1,1,'legacy','#P0LYQ2','Legacy','#Q2L0Y','Opponent',15,2,'warEnded','PARTIAL');
        """)
        await connection.execute(
            """INSERT INTO excel_reports(id,war_id,clan_id,report_type,
            file_name,file_path,checksum) VALUES(1,1,1,'NORMAL','legacy.xlsx',$1,$2)""",
            str(path),
            checksum,
        )
        if revision in {"20260927_01", "20260927_03"}:
            await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), "20260928_05")
        payload = json.dumps(
            {
                "caption": "Historical caption",
                "file_path": str(path),
                "file_name": "legacy.xlsx",
                "checksum": checksum,
                "recipients": [{"chat_id": 1001, "recipient_type": "ADMIN_DM", "admin_user_id": 1}],
            }
        )
        await connection.execute(
            """INSERT INTO outbox_messages(id,clan_id,war_id,excel_report_id,kind,idempotency_key,payload,status)
            VALUES(1,1,1,1,'NORMAL_REPORT','normal-report:1',$1,'PARTIALLY_SENT')""",
            payload,
        )
        await connection.execute("""INSERT INTO outbox_deliveries(outbox_message_id,telegram_chat_id,recipient_type,admin_user_id,status)
            VALUES(1,1001,'ADMIN_DM',1,'PENDING'),(1,1002,'ADMIN_DM',1,'SENT');
            INSERT INTO cwl_seasons(id,clan_id,season,state) VALUES(1,1,'2026-09','ended');
            INSERT INTO cwl_wars(id,cwl_season_id,clan_id,war_tag,round_index,state,team_size,end_time)
            VALUES(1,1,1,'#2PQL',1,'warEnded',15,now());
            INSERT INTO cwl_discoveries(clan_id,season,war_tag,round_index,status)
            VALUES(1,'2026-09','#2PQL',1,'OWN_COMPLETE');
        """)
        await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), "head")
        assert await connection.fetchval("SELECT status FROM cwl_discoveries") == "OWN_RECONCILING"
        assert await connection.fetchval(
            "SELECT reconciliation_deadline FROM cwl_discoveries"
        ) > datetime.now(UTC)
        history = json.loads(
            await connection.fetchval("SELECT revision_history FROM excel_reports")
        )
        assert history[0]["checksum"] == checksum
        assert history[0]["legacy"]
        saved = json.loads(
            await connection.fetchval(
                "SELECT report_payload FROM outbox_deliveries WHERE status='SENT'"
            )
        )
        assert saved["caption"] == "Historical caption"
        assert load_workbook(path).active["A1"].value == "Legacy workbook retained"
        before = await connection.fetch("SELECT * FROM outbox_deliveries ORDER BY id")
        await migrate(url.replace("postgresql://", "postgresql+asyncpg://"), "head")
        assert await connection.fetch("SELECT * FROM outbox_deliveries ORDER BY id") == before
        engine = create_async_engine(url.replace("postgresql://", "postgresql+asyncpg://"))
        try:
            bot = FakeBot()
            worker = OutboxWorker(async_sessionmaker(engine, expire_on_commit=False), bot, tmp_path)
            await worker.deliver_pending()
            await worker.deliver_pending()
            assert bot.documents == [1001]
        finally:
            await engine.dispose()
    finally:
        if connection:
            await connection.close()
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()
