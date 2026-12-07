"""Server-derived data quality, independent from catalogue approval."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.village.models import VillageSectionState


class ImportStatus(StrEnum):
    CURRENT = "accepted_current"
    STALE = "stale_preserved"
    DUPLICATE = "duplicate"
    CONFLICT = "equal_time_conflict"
    UNDATED = "undated"


@dataclass(frozen=True)
class SectionQuality:
    section: str
    status: ImportStatus
    capture_at: datetime | None
    reference_observation_id: int | None


def quality_text(quality: SectionQuality) -> str:
    labels = {
        ImportStatus.CURRENT: "обновление текущего состояния",
        ImportStatus.STALE: "старый снимок: только сохранение и уточнение истории",
        ImportStatus.DUPLICATE: "повтор состояния",
        ImportStatus.CONFLICT: "конфликт на одной дате: нужен свежий экспорт",
        ImportStatus.UNDATED: "дата неизвестна: сохраняется без датированной проекции",
    }
    return f"{quality.section}: {labels[quality.status]}"


async def classify(
    session: AsyncSession, account_id: int, payload: dict
) -> tuple[SectionQuality, ...]:
    at = datetime.fromisoformat(payload["source_at"]) if payload["source_at"] else None
    result = []
    for section in payload["sections"]:
        current = await session.get(VillageSectionState, (account_id, section))
        if at is None:
            status = ImportStatus.UNDATED
        elif current is None or at > current.source_at:
            status = ImportStatus.CURRENT
        elif at < current.source_at:
            status = ImportStatus.STALE
        else:
            records = [r for r in payload["records"] if r["section"] == section]
            status = ImportStatus.DUPLICATE if records == current.records else ImportStatus.CONFLICT
        result.append(
            SectionQuality(section, status, at, current.observation_id if current else None)
        )
    return tuple(result)
