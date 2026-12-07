from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from test_postgres_integration import FakeBot, make_clan, make_user

from app.api.exceptions import ClashApiNotFound
from app.models import CWLDiscovery
from app.services.tracker import Tracker

pytestmark = pytest.mark.asyncio


async def seed_reconciliation(factory, *, expired):
    async with factory() as session:
        user = await make_user(session, 88001)
        clan = await make_clan(session, "#P0LYQ2", user)
        session.add(
            CWLDiscovery(
                clan_id=clan.id,
                season="2026-09",
                war_tag="#2PQL",
                round_index=1,
                status="OWN_RECONCILING",
                next_attempt_at=datetime.now(UTC) - timedelta(minutes=10),
                reconciliation_deadline=datetime.now(UTC) + timedelta(hours=-1 if expired else 1),
            )
        )
        await session.commit()
        return clan.id


async def test_previous_season_reconciliation_deadline_is_enforced(pg_factory, tmp_path):
    clan_id = await seed_reconciliation(pg_factory, expired=True)
    tracker = Tracker(pg_factory, object(), tmp_path, FakeBot())
    group = {"season": "2026-10", "state": "preparation", "rounds": [], "clans": []}
    await tracker._persist_cwl(clan_id, group)
    async with pg_factory() as session:
        old = await session.scalar(select(CWLDiscovery).where(CWLDiscovery.season == "2026-09"))
        assert old.status == "OWN_FINAL_PARTIAL", (
            "A bounded deadline must terminate old reconciliation after group switches season"
        )


class GroupUnavailable:
    def __init__(self):
        self.war_calls = 0

    async def get_league_group(self, tag):
        raise ClashApiNotFound("No current group")

    async def get_cwl_war(self, tag):
        self.war_calls += 1
        raise ClashApiNotFound("No retained war")


async def test_known_cwl_reconciliation_runs_without_current_group(pg_factory, tmp_path):
    clan_id = await seed_reconciliation(pg_factory, expired=False)
    client = GroupUnavailable()
    tracker = Tracker(pg_factory, client, tmp_path, FakeBot())
    await tracker._sync_cwl_clan(clan_id)
    assert client.war_calls == 1, (
        "Known due warTag should reconcile independently of current group lookup"
    )
