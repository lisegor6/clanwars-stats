"""Versioned API-only completed levels, never added to overlapping export totals.

Player responses have no game snapshot timestamp. Response dates are observation
dates, not exact upgrade completion dates or proof of monthly/full completion.
The derived counters live atomically inside the append-only profile fact.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from itertools import islice, pairwise

from sqlalchemy import func, select

from app.village.canonical import Catalogue
from app.village.models import VillageProfileFact, VillageProfileHistoryPoint
from app.village.ownership import OwnershipService
from app.village.profile_projection import profile_sections
from app.village.security import PrivateActor
from app.village.upgrade_history import CompletedDelta, delta


def counters(catalogue: Catalogue, profile: dict, received: datetime) -> dict:
    result: dict = {"catalogue": catalogue.version, "villages": {}}
    if not catalogue.applies(received):
        return result
    for village, hall_field in (("home", "townHallLevel"), ("builder", "builderHallLevel")):
        hall = profile.get(hall_field)
        if type(hall) is not int or not 1 <= hall <= 30:
            continue
        records = {
            (s.section, r["data_id"]): r
            for s in profile_sections(catalogue, village, profile)
            for r in s.records
        }
        known, completed = [], []
        for definition in catalogue.definitions:
            record = records.get((definition.section, definition.data_id))
            if record is None or definition.branch != "level":
                continue
            # A mapped name is not evidence that the entire API collection is a
            # complete export. Only explicitly returned singleton entities count.
            if dict(definition.counts).get(hall) != 1 or definition.instances:
                continue
            cap = max((t.target for t in definition.transitions if t.hall <= hall), default=0)
            if not 0 <= record["level"] <= cap:
                continue  # Conflicting cap/TH may be stale; no fictional milestones.
            for transition in definition.transitions:
                key = f"{definition.key}:{transition.target}"
                known.append(key)
                if transition.hall <= hall and transition.target <= record["level"]:
                    completed.append([key, 1])
        result["villages"][village] = {
            "catalogue": catalogue.version,
            "village": village,
            "hall": hall,
            "known": sorted(known),
            "completed": sorted(completed),
        }
    return result


def remember_high_water(current: dict, previous: dict | None) -> dict:
    """Cached rollback followed by recovery must not become duplicate upgrades.

    Keep actual observations unmodified for conflict diagnostics. The monotonic
    counter is separately versioned; absent objects never become known by fiat.
    """
    if previous is None or previous.get("catalogue") != current["catalogue"]:
        previous = {"villages": {}}
    memory = {v: list(rows) for v, rows in previous.get("memory", {}).items()}
    for village, old in previous.get("villages", {}).items():
        memory.setdefault(village, old.get("highest", old.get("completed", [])))
    for village, state in current["villages"].items():
        highest = dict(memory.get(village, []))
        for milestone, copies in state["completed"]:
            highest[milestone] = max(highest.get(milestone, 0), copies)
        state["highest"] = sorted([milestone, copies] for milestone, copies in highest.items())
        memory[village] = state["highest"]
    current["memory"] = memory
    return current


def observed_delta(before: dict, after: dict) -> CompletedDelta:
    actual = delta(before, after)
    stable = delta(
        dict(before, completed=before.get("highest", before["completed"])),
        dict(after, completed=after.get("highest", after["completed"])),
    )
    return CompletedDelta(stable.completed, actual.regressions, actual.noncomparable)


@dataclass(frozen=True)
class ProfileChange:
    before_received: datetime
    after_received: datetime
    change: CompletedDelta
    hall_changed: bool


@dataclass(frozen=True)
class ProfileHistory:
    changes: tuple[ProfileChange, ...]
    has_more: bool
    baseline_only: bool


class ProfileHistoryService:
    PAGE_SIZE = 8

    def __init__(self, ownership: OwnershipService):
        self.ownership = ownership

    @asynccontextmanager
    async def page(
        self,
        actor: PrivateActor,
        link: int,
        generation: str,
        village: str,
        catalogue: str,
        page: int = 0,
    ) -> AsyncIterator[ProfileHistory]:
        if (
            village not in {"home", "builder"}
            or type(page) is not int
            or not 0 <= page <= 999
            or type(catalogue) is not str
            or not 1 <= len(catalogue) <= 128
        ):
            raise ValueError("Invalid API history page")
        async with self.ownership.authorized_session(actor, link, generation) as (session, account):
            p = VillageProfileFact
            h = VillageProfileHistoryPoint
            progress = func.coalesce(h.progress, p.payload["_canonical_progress"])
            rows = (
                await session.execute(
                    select(p, progress.label("history_progress"))
                    .outerjoin(h, h.fact_id == p.id)
                    .where(
                        p.account_id == account.account_id,
                        progress["catalogue"].as_string() == catalogue,
                        progress["villages"][village].is_not(None),
                    )
                    .order_by(p.received_at.desc(), p.id.desc())
                    .offset(page * self.PAGE_SIZE)
                    .limit(self.PAGE_SIZE + 2)
                )
            ).all()
            changes = []
            for newer_row, older_row in islice(pairwise(rows), self.PAGE_SIZE):
                newer, after_progress = newer_row
                older, before_progress = older_row
                before = before_progress["villages"].get(village)
                after = after_progress["villages"].get(village)
                if before is None or after is None:
                    continue
                changes.append(
                    ProfileChange(
                        older.received_at,
                        newer.received_at,
                        observed_delta(before, after),
                        before["hall"] != after["hall"],
                    )
                )
            yield ProfileHistory(tuple(changes), len(rows) > self.PAGE_SIZE + 1, len(rows) == 1)
