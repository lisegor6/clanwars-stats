"""Synthetic scale probes for the actual PostgreSQL chronology/read indexes."""

import json

from sqlalchemy import text

pytest_plugins = ("test_village_ingestion",)


async def test_account_capture_and_backfill_queries_use_indexes_at_scale(workflow, pg_factory):
    _, account, _ = workflow
    async with pg_factory() as session, session.begin():
        await session.execute(
            text("""
            INSERT INTO village_observations(account_id,import_key,raw_hash,gameplay_hash,
              source_at,received_at,schema_version,payload)
            SELECT :account,repeat(md5(i::text),2),repeat('a',64),repeat('b',64),
              '2026-10-01'::timestamptz - i * interval '1 minute',
              '2026-10-01'::timestamptz,'synthetic-scale','{"sections":[],"records":[]}'::jsonb
            FROM generate_series(1,6000) i;
        """),
            {"account": account.account_id},
        )
        await session.execute(
            text("""
            INSERT INTO village_chronology_points(observation_id,section,account_id,source_at,semantic_hash)
            SELECT id,'heroes',account_id,source_at,repeat('c',64) FROM village_observations
            WHERE account_id=:account
        """),
            {"account": account.account_id},
        )
        await session.execute(text("ANALYZE village_observations"))
        await session.execute(text("ANALYZE village_chronology_points"))
        probes = [
            (
                "SELECT id FROM village_observations WHERE account_id=:account ORDER BY source_at DESC LIMIT 1",
                "ix_village_observation_capture",
            ),
            (
                "SELECT id FROM village_observations WHERE account_id=:account AND id>3000 ORDER BY id LIMIT 10",
                # A single-account fixture permits the equally bounded primary-key
                # scan; do not force the planner away from its cheaper valid plan.
                ("ix_village_observation_id", "village_observations_pkey"),
            ),
            (
                (
                    "SELECT source_at,min(semantic_hash),max(semantic_hash) FROM village_chronology_points "
                    "WHERE account_id=:account AND section='heroes' AND source_at<'2026-09-29' "
                    "GROUP BY source_at ORDER BY source_at DESC LIMIT 3"
                ),
                "ix_village_point_time",
            ),
        ]
        for query, index in probes:
            plan = await session.scalar(
                text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query),
                {"account": account.account_id},
            )
            expected = (index,) if isinstance(index, str) else index
            serialized = json.dumps(plan)
            assert any(name in serialized for name in expected)
            assert '"Node Type": "Seq Scan"' not in serialized
