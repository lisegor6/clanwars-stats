"""Persistent owner-provided export workflow, without catalogue approval.

Preview writes only temporary data. Confirm serializes with revoke, commits facts,
section projections and change intervals together. Unknown capture times are
retained as observations but cannot displace dated states or invent history.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select

from app.village.canonical import Catalogue, project
from app.village.export import VillageExport, parse_export
from app.village.models import (
    VillageImportPreview,
    VillageLink,
    VillageObservation,
    VillageSectionState,
    VillageStateChange,
)
from app.village.ownership import OwnershipService
from app.village.quality import SectionQuality, classify
from app.village.security import PersonalAccessDenied, PrivateActor


@dataclass(frozen=True)
class ImportPreview:
    nonce: str
    gameplay_hash: str
    source_at: datetime | None
    sections: tuple[str, ...]
    identity_confirmed: bool
    expires_at: datetime
    quality: tuple[SectionQuality, ...] = ()
    home_hall: int | None = None
    builder_hall: int | None = None


@dataclass(frozen=True)
class ImportResult:
    observation_id: int
    updated_sections: tuple[str, ...]
    quality: tuple[SectionQuality, ...] = ()
    repeated_confirmation: bool = False


@dataclass(frozen=True)
class SectionView:
    section: str
    source_at: datetime
    revision: int
    records_json: str


def encode(export: VillageExport) -> dict:
    return {
        "source_at": export.source_at.isoformat() if export.source_at else None,
        "received_at": export.received_at.isoformat(),
        "sections": list(export.present_sections),
        "records": [asdict(record) for record in export.records],
        "extra": json.loads(export.extra_json),
        "gameplay_hash": export.content_hash,
        "identity_confirmed": export.identity_confirmed,
        "schema_version": export.schema_version,
    }


def semantic_records(records: list[dict]) -> list[dict]:
    # A running timer/cooldown is observation metadata, not a finished upgrade.
    counts: Counter[str] = Counter()
    for record in records:
        item = {key: value for key, value in record.items() if key != "timer"}
        count = item.pop("count")
        details = json.loads(item.pop("details_json"))
        details.pop("helper_cooldown", None)
        item["details"] = details
        counts[json.dumps(item, sort_keys=True)] += count
    return [dict(json.loads(key), count=count) for key, count in sorted(counts.items())]


def observed_hall(records: list[dict], section: str, data_id: int) -> int | None:
    matching = [r for r in records if r["section"] == section and r["data_id"] == data_id]
    if len(matching) == 1 and matching[0]["count"] == 1 and type(matching[0]["level"]) is int:
        return matching[0]["level"]
    return None


async def index_calculation(session, observation: VillageObservation, catalogue: Catalogue) -> None:
    """One canonical path for confirmation and bounded legacy catch-up."""
    from app.village.facade import HALL, REQUIRED
    from app.village.special_conditions import ExportContext
    from app.village.upgrade_history import index_projection

    if observation.source_at is None:
        return
    for village, (section, numeric_id) in HALL.items():
        hall = observed_hall(observation.payload["records"], section, numeric_id)
        if hall is None:
            continue
        projection = project(
            catalogue,
            village,
            hall,
            tuple(
                r
                for r in observation.payload["records"]
                if r["section"] in REQUIRED[village]
                or (village == "home" and r["section"] == "guardians")
            ),
            frozenset(observation.payload["sections"]),
            observation_consistent=catalogue.applies(observation.source_at),
            level_progress=True,
            context=ExportContext(
                tuple(observation.payload["records"]),
                frozenset(observation.payload["sections"]),
                catalogue.applies(observation.source_at),
            ),
        )
        await index_projection(session, observation, projection)


class ImportService:
    def __init__(self, ownership: OwnershipService, catalogue: Catalogue | None = None) -> None:
        self.ownership = ownership
        if catalogue is not None:
            catalogue.validate()
        self.catalogue = catalogue

    async def resolve_preview(self, actor: PrivateActor, nonce: str) -> tuple[int, str, str]:
        """Recover a DB-bound confirmation after restart without storing raw JSON in FSM."""
        actor.require()
        if len(nonce) != 32 or any(c not in "0123456789abcdef" for c in nonce):
            raise PersonalAccessDenied("Импорт недоступен.")
        async with self.ownership.factory() as session:
            row = await session.execute(
                select(VillageImportPreview, VillageLink)
                .join(VillageLink, VillageLink.id == VillageImportPreview.link_id)
                .where(
                    VillageImportPreview.nonce == nonce,
                    VillageLink.telegram_user_id == actor.user_id,
                    VillageLink.unlinked_at.is_(None),
                )
            )
            pair = row.first()
            if pair is None:
                raise PersonalAccessDenied("Импорт недоступен.")
            preview, link = pair
            if preview.generation != link.generation:
                raise PersonalAccessDenied("Импорт недоступен.")
            digest = preview.payload.get("gameplay_hash")
            if preview.status == "DONE" and preview.observation_id is not None:
                observation = await session.get(VillageObservation, preview.observation_id)
                digest = observation.gameplay_hash if observation is not None else None
            if not isinstance(digest, str):
                raise PersonalAccessDenied("Импорт недоступен.")
            return link.id, link.generation, digest

    async def preview(
        self, actor: PrivateActor, link_id: int, generation: str, raw: bytes | str
    ) -> ImportPreview:
        async with self.ownership.authorized_session(actor, link_id, generation) as (
            session,
            account,
        ):
            now = self.ownership.clock()
            export = parse_export(raw, received_at=now, selected_tag=account.player_tag)
            payload = encode(export)
            nonce = uuid.uuid4().hex
            deadline = now + timedelta(minutes=10)
            # One outstanding preview per link. No observation/history mutation.
            await session.execute(
                delete(VillageImportPreview).where(
                    VillageImportPreview.link_id == link_id,
                    VillageImportPreview.status == "PENDING",
                )
            )
            # Bounded cleanup, not unbounded maintenance on each import.
            expired = (
                select(VillageImportPreview.nonce)
                .where(VillageImportPreview.expires_at <= now)
                .order_by(VillageImportPreview.expires_at)
                .limit(100)
                .with_for_update(skip_locked=True)
            )
            await session.execute(
                delete(VillageImportPreview).where(VillageImportPreview.nonce.in_(expired))
            )
            session.add(
                VillageImportPreview(
                    nonce=nonce,
                    link_id=link_id,
                    generation=generation,
                    created_at=now,
                    expires_at=deadline,
                    status="PENDING",
                    payload=payload,
                    raw_hash=hashlib.sha256(
                        raw.encode() if isinstance(raw, str) else raw
                    ).hexdigest(),
                )
            )
            return ImportPreview(
                nonce,
                export.content_hash,
                export.source_at,
                export.present_sections,
                export.identity_confirmed,
                deadline,
                await classify(session, account.account_id, payload),
                observed_hall(payload["records"], "buildings", 1000001),
                observed_hall(payload["records"], "buildings2", 1000034),
            )

    async def cancel(self, actor: PrivateActor, link_id: int, generation: str, nonce: str) -> None:
        async with self.ownership.authorized_session(actor, link_id, generation) as (session, _):
            preview = await session.scalar(
                select(VillageImportPreview)
                .where(VillageImportPreview.nonce == nonce)
                .with_for_update()
            )
            if (
                preview
                and preview.link_id == link_id
                and preview.generation == generation
                and preview.status == "PENDING"
            ):
                preview.status, preview.payload = "CANCELLED", {}

    async def confirm(
        self,
        actor: PrivateActor,
        link_id: int,
        generation: str,
        nonce: str,
        gameplay_hash: str,
        *,
        confirm_identity: bool = False,
    ) -> ImportResult:
        if type(confirm_identity) is not bool:
            raise ValueError("Expected literal boolean")
        async with self.ownership.authorized_session(actor, link_id, generation) as (
            session,
            account,
        ):
            preview = await session.scalar(
                select(VillageImportPreview)
                .where(VillageImportPreview.nonce == nonce)
                .with_for_update()
            )
            if (
                not preview
                or preview.link_id != link_id
                or preview.generation != generation
                or preview.expires_at <= self.ownership.clock()
            ):
                raise PersonalAccessDenied("Импорт устарел. Пришлите экспорт заново.")
            if preview.status == "DONE" and preview.observation_id is not None:
                observation = await session.get(VillageObservation, preview.observation_id)
                if observation is not None and observation.gameplay_hash == gameplay_hash:
                    return ImportResult(
                        observation.id,
                        (),
                        await classify(session, account.account_id, observation.payload),
                        True,
                    )
            payload = preview.payload
            if preview.status != "PENDING" or payload.get("gameplay_hash") != gameplay_hash:
                raise PersonalAccessDenied("Импорт недоступен.")
            if payload["identity_confirmed"] is not True and confirm_identity is not True:
                raise PersonalAccessDenied(
                    "Экспорт без тега требует отдельного подтверждения аккаунта."
                )
            source_at = (
                datetime.fromisoformat(payload["source_at"]) if payload["source_at"] else None
            )
            # Same game state at a NEW capture time confirms freshness; exact retry
            # at the same capture time does not create a second observation.
            import_key = hashlib.sha256(
                json.dumps(
                    [
                        payload["schema_version"],
                        gameplay_hash,
                        payload["source_at"],
                        None if source_at else payload["received_at"],
                    ],
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
            observation = await session.scalar(
                select(VillageObservation).where(
                    VillageObservation.account_id == account.account_id,
                    VillageObservation.import_key == import_key,
                )
            )
            if observation is None:
                observation = VillageObservation(
                    account_id=account.account_id,
                    import_key=import_key,
                    raw_hash=preview.raw_hash,
                    gameplay_hash=gameplay_hash,
                    source_at=source_at,
                    received_at=datetime.fromisoformat(payload["received_at"]),
                    schema_version=payload["schema_version"],
                    payload=payload,
                )
                session.add(observation)
                await session.flush()
            updated = []
            quality = await classify(session, account.account_id, payload)
            if source_at is not None:
                for section in payload["sections"]:
                    records = [r for r in payload["records"] if r["section"] == section]
                    current = await session.get(VillageSectionState, (account.account_id, section))
                    if current and source_at <= current.source_at:
                        continue  # Equal-time disagreement is retained, never last-writer-wins.
                    if current is None:
                        session.add(
                            VillageSectionState(
                                account_id=account.account_id,
                                section=section,
                                observation_id=observation.id,
                                source_at=source_at,
                                revision=1,
                                records=records,
                            )
                        )
                    else:
                        if semantic_records(current.records) != semantic_records(records):
                            session.add(
                                VillageStateChange(
                                    account_id=account.account_id,
                                    observation_id=observation.id,
                                    section=section,
                                    lower_at=current.source_at,
                                    upper_at=source_at,
                                    before=current.records,
                                    after=records,
                                )
                            )
                        current.records = records
                        current.source_at = source_at
                        current.observation_id = observation.id
                        current.revision += 1
                    updated.append(section)
            preview.status, preview.observation_id, preview.payload = "DONE", observation.id, {}
            from app.village.chronology import index_observation

            await index_observation(session, observation)
            if self.catalogue is not None:
                await index_calculation(session, observation, self.catalogue)
            return ImportResult(observation.id, tuple(updated), quality)

    async def cleanup_previews(self, *, limit: int = 100) -> int:
        """Expired previews only; permanent observations/history never expire.

        DONE receipts live until original 10-minute deadline. The immutable import
        key still deduplicates a re-upload after receipt deletion.
        Row locks SKIP LOCKED avoid racing a confirming transaction.
        """
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("Invalid cleanup batch")
        async with self.ownership.factory() as session, session.begin():
            rows = (
                await session.scalars(
                    select(VillageImportPreview)
                    .where(VillageImportPreview.expires_at <= self.ownership.clock())
                    .order_by(VillageImportPreview.expires_at, VillageImportPreview.nonce)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for row in rows:
                await session.delete(row)
            return len(rows)

    @asynccontextmanager
    async def view(
        self, actor: PrivateActor, link_id: int, generation: str
    ) -> AsyncIterator[tuple[SectionView, ...]]:
        """Hold ownership gate through caller's render/send; no API or writes."""
        async with self.ownership.authorized_session(actor, link_id, generation) as (
            session,
            account,
        ):
            states = (
                await session.scalars(
                    select(VillageSectionState)
                    .where(VillageSectionState.account_id == account.account_id)
                    .order_by(VillageSectionState.section)
                )
            ).all()
            yield tuple(
                SectionView(
                    s.section,
                    s.source_at,
                    s.revision,
                    json.dumps(s.records, ensure_ascii=False, sort_keys=True),
                )
                for s in states
            )
