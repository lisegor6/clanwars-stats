"""Populated schema13 recovery never mutates original API evidence."""

import json
import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import asyncpg
from test_populated_upgrades import migrate
from test_village_hall_episodes import catalogue
from test_village_ingestion import NOW
from test_village_profile_projection import payload

from app.village.profile_history import counters, observed_delta


async def test_populated_13_reconstructs_lost_memory_and_historical_recovery():
    parts = urlsplit(
        os.environ["TEST_DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://")
    )
    name = "cw_memory_" + uuid.uuid4().hex
    admin = await asyncpg.connect(urlunsplit(parts))
    connection = None
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
        url = urlunsplit(parts._replace(path="/" + name))
        migration_url = url.replace("postgresql://", "postgresql+asyncpg://")
        await migrate(migration_url, "20261001_13")
        connection = await asyncpg.connect(url)
        await connection.execute("INSERT INTO village_accounts(id,player_tag) VALUES(1,'#P0LYQ2')")
        evidence = []
        for index, raw in enumerate((payload(3), {}, payload(2), payload(3)), 1):
            progress = counters(catalogue(), raw, NOW)
            for state in progress["villages"].values():
                state["highest"] = state["completed"]  # reproduce lost v13 memory
            encoded = json.dumps({"_canonical_progress": progress, "original_marker": index})
            evidence.append(encoded)
            await connection.execute(
                "INSERT INTO village_profile_facts(id,account_id,request_key,received_at,content_hash,payload) VALUES($1,1,$2,$3,$4,$5::jsonb)",
                index,
                str(index) * 32,
                NOW,
                "a" * 64,
                encoded,
            )
        await migrate(migration_url, "head")
        await migrate(migration_url, "head")  # no duplicate rebuild
        rows = await connection.fetch(
            "SELECT f.payload,h.progress AS history_progress FROM village_profile_facts f JOIN village_profile_history_points h ON h.fact_id=f.id ORDER BY f.id"
        )
        assert [json.loads(row["payload"]) for row in rows] == [
            json.loads(value) for value in evidence
        ]
        before, after = [
            json.loads(rows[n]["history_progress"])["villages"]["home"] for n in (2, 3)
        ]
        assert observed_delta(before, after).completed == ()
        missing = json.loads(rows[1]["history_progress"])
        assert missing["villages"] == {} and ["hero:3", 1] in missing["memory"]["home"]
        memory = json.loads(
            await connection.fetchval(
                "SELECT progress FROM village_profile_memories WHERE account_id=1 AND catalogue_version='synthetic-v1'"
            )
        )
        assert ["hero:3", 1] in memory["memory"]["home"]
        assert await connection.fetchval("SELECT count(*) FROM village_profile_memories") == 1
    finally:
        if connection:
            await connection.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}"')
        await admin.close()
