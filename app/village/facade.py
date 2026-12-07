"""Immutable observed-state DTO and explicit exact-calculation gate.

No research ingestion, HTTP, rendering or game history writes on read paths.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select

from app.village.canonical import Catalogue, Projection, percentage, project
from app.village.models import (
    VillageCalculationPoint,
    VillageChronologyPoint,
    VillageLink,
    VillageObservation,
    VillageProfileFact,
    VillageProfileJob,
    VillageProfileState,
    VillageSectionState,
)
from app.village.ownership import OwnershipService
from app.village.profile_projection import profile_sections
from app.village.security import OwnedAccount, PersonalAccessDenied, PrivateActor
from app.village.special_conditions import ExportContext

REQUIRED = {
    "home": (
        "buildings",
        "traps",
        "units",
        "siege_machines",
        "heroes",
        "spells",
        "pets",
    ),
    "builder": ("buildings2", "traps2", "units2", "heroes2"),
}
HALL = {"home": ("buildings", 1000001), "builder": ("buildings2", 1000034)}
DISPLAY = {"home": REQUIRED["home"] + ("equipment", "guardians"), "builder": REQUIRED["builder"]}


@dataclass(frozen=True)
class ObservedSection:
    section: str
    observation_id: int
    capture_at: datetime | None
    received_at: datetime
    records_json: str
    conflicts: bool
    source: str = "export"
    source_id: int | None = None
    # Per-source portions of mixed sections, not a fabricated common capture date.
    provenance: tuple[tuple[str, datetime | None, datetime, int], ...] = ()


@dataclass(frozen=True)
class VillageView:
    account: OwnedAccount
    village: str
    hall_level: int | None
    sections: tuple[ObservedSection, ...]
    missing_sections: tuple[str, ...]
    warnings: tuple[str, ...]
    settings_json: str
    catalogue_version: str | None = None
    scope_version: str = "home-builder-levels-without-equipment-helpers-v2"
    exact_percent: str | None = None
    full: bool | None = None
    profile_json: str | None = None
    profile_checked_at: datetime | None = None
    profile_error: str | None = None
    projection: Projection | None = None


class VillageFacade:
    def __init__(
        self,
        ownership: OwnershipService,
        catalogue: Catalogue | None = None,
    ):
        self.ownership = ownership
        if catalogue is not None:
            catalogue.validate()
        self.catalogue = catalogue
        self._calculations = asyncio.Semaphore(2)

    @asynccontextmanager
    async def view(
        self,
        actor: PrivateActor,
        link_id: int,
        generation: str,
        village: str,
        *,
        observation_id: int | None = None,
    ) -> AsyncIterator[VillageView]:
        if village not in REQUIRED:
            raise ValueError("Unknown village")
        if observation_id is not None and (type(observation_id) is not int or observation_id <= 0):
            raise ValueError("Invalid observation selection")
        async with self.ownership.authorized_session(actor, link_id, generation) as (
            session,
            account,
        ):
            link = await session.get(VillageLink, link_id)
            assert link is not None
            warnings = ["Каталог не подтверждён: точный процент уровней недоступен."]
            selected = None
            if observation_id is not None:
                selected = await session.get(VillageObservation, observation_id)
                if selected is None or selected.account_id != account.account_id:
                    raise PersonalAccessDenied("Наблюдение недоступно.")
            states = (
                await session.scalars(
                    select(VillageSectionState)
                    .where(
                        VillageSectionState.account_id == account.account_id,
                        VillageSectionState.section.in_(DISPLAY[village]),
                    )
                    .order_by(VillageSectionState.section)
                )
            ).all()
            if selected is None and not states:
                selected = await session.scalar(
                    select(VillageObservation)
                    .where(
                        VillageObservation.account_id == account.account_id,
                    )
                    .order_by(VillageObservation.received_at.desc(), VillageObservation.id.desc())
                    .limit(1)
                )
            sections = []
            if selected is not None:
                if selected.source_at is None:
                    warnings.append(
                        "Сохранено: дата игрового снимка неизвестна; не используется как датированное текущее состояние."
                    )
                else:
                    warnings.append(
                        "Показано выбранное наблюдение, не автоматически самое новое состояние."
                    )
                for name in DISPLAY[village]:
                    if name in selected.payload.get("sections", []):
                        records = [r for r in selected.payload["records"] if r["section"] == name]
                        peers = []
                        if selected.source_at is not None:
                            peers = list(
                                (
                                    await session.scalars(
                                        select(VillageObservation)
                                        .where(
                                            VillageObservation.account_id == account.account_id,
                                            VillageObservation.source_at == selected.source_at,
                                        )
                                        .order_by(VillageObservation.id)
                                        .limit(6)
                                    )
                                ).all()
                            )
                        conflict = len(peers) > 5 or any(
                            name in peer.payload.get("sections", [])
                            and [r for r in peer.payload["records"] if r["section"] == name]
                            != records
                            for peer in peers
                        )
                        sections.append(
                            ObservedSection(
                                name,
                                selected.id,
                                selected.source_at,
                                selected.received_at,
                                json.dumps(records, ensure_ascii=False),
                                conflict,
                            )
                        )
            else:
                for state in states:
                    observation = await session.get(VillageObservation, state.observation_id)
                    assert observation is not None
                    # Bounded equal-time conflict evidence; overflow is itself uncertainty.
                    peers = list(
                        (
                            await session.scalars(
                                select(VillageObservation)
                                .where(
                                    VillageObservation.account_id == account.account_id,
                                    VillageObservation.source_at == state.source_at,
                                )
                                .order_by(VillageObservation.id)
                                .limit(6)
                            )
                        ).all()
                    )
                    conflict = len(peers) > 5 or any(
                        state.section in peer.payload.get("sections", [])
                        and [r for r in peer.payload["records"] if r["section"] == state.section]
                        != state.records
                        for peer in peers
                    )
                    sections.append(
                        ObservedSection(
                            state.section,
                            observation.id,
                            state.source_at,
                            observation.received_at,
                            json.dumps(state.records, ensure_ascii=False),
                            conflict,
                        )
                    )
            missing = tuple(s for s in REQUIRED[village] if s not in {s.section for s in sections})
            if missing:
                warnings.append("Неполные данные: отсутствуют разделы " + ", ".join(missing))
            if any(s.conflicts for s in sections):
                warnings.append(
                    "Противоречивые состояния на одной игровой дате: пришлите свежий экспорт."
                )
            dates = {s.capture_at for s in sections}
            if len(dates) > 1:
                warnings.append(
                    "Разделы из разных снимков; согласованность этапа ратуши не подтверждена."
                )
            section, hall_id = HALL[village]
            halls = [
                r["level"]
                for s in sections
                if s.section == section
                for r in json.loads(s.records_json)
                if r["data_id"] == hall_id and r["count"] == 1 and type(r["level"]) is int
            ]
            hall = halls[0] if len(halls) == 1 else None
            if hall is None:
                warnings.append("Уровень ратуши неизвестен или неоднозначен.")
            # Flag legacy observations awaiting periodic chronology index catch-up.
            pending = await session.scalar(
                select(VillageObservation.id)
                .where(
                    VillageObservation.account_id == account.account_id,
                    VillageObservation.source_at.is_not(None),
                    ~select(VillageChronologyPoint.observation_id)
                    .where(VillageChronologyPoint.observation_id == VillageObservation.id)
                    .exists(),
                    func.jsonb_array_length(VillageObservation.payload["sections"]) > 0,
                )
                .limit(1)
            )
            if pending:
                warnings.append(
                    "Хронология старых наблюдений ещё обрабатывается; история пока неполная."
                )
            profile_json = None
            checked_at = None
            job = await session.get(VillageProfileJob, link_id)
            if observation_id is None:
                profile_state = await session.get(VillageProfileState, account.account_id)
                if profile_state is not None:
                    fact = await session.get(VillageProfileFact, profile_state.fact_id)
                    assert fact is not None
                    profile_json = json.dumps(fact.payload, ensure_ascii=False, sort_keys=True)
                    checked_at = profile_state.checked_at
                    api_hall = fact.payload.get(
                        "townHallLevel" if village == "home" else "builderHallLevel"
                    )
                    if hall is not None and api_hall is not None and hall != api_hall:
                        warnings.append(
                            "API и экспорт показывают разные ратуши. Они не объединены: нужен свежий экспорт."
                        )
                    elif self.catalogue is not None and hall is not None and api_hall == hall:
                        replacements = {s.section: s for s in sections}
                        changed = False
                        for incoming in profile_sections(self.catalogue, village, fact.payload):
                            previous = replacements.get(incoming.section)
                            if (
                                previous
                                and previous.capture_at
                                and previous.capture_at > checked_at
                            ):
                                continue  # A provably newer export wins over an older response.
                            old = json.loads(previous.records_json) if previous else []
                            records_by_id = {r["data_id"]: r for r in old}
                            api_ids = set()
                            conflict = bool(previous and previous.conflicts)
                            for r in incoming.records:
                                original = records_by_id.get(r["data_id"])
                                if (
                                    original
                                    and original["level"] is not None
                                    and original["level"] > r["level"]
                                ):
                                    conflict = True  # Cached/regressing API must not roll back a proven level.
                                    continue
                                records_by_id[r["data_id"]] = r
                                api_ids.add(r["data_id"])
                            provenance: list[tuple[str, datetime | None, datetime, int]] = []
                            if api_ids:
                                provenance.append(("official_api", None, checked_at, len(api_ids)))
                            kept = sum(r["count"] for r in old if r["data_id"] not in api_ids)
                            if kept and previous:
                                provenance.append(
                                    ("export", previous.capture_at, previous.received_at, kept)
                                )
                            replacements[incoming.section] = ObservedSection(
                                incoming.section,
                                previous.observation_id if previous else 0,
                                None,
                                fact.received_at,
                                json.dumps(list(records_by_id.values()), ensure_ascii=False),
                                conflict,
                                "official_api",
                                fact.id,
                                tuple(provenance),
                            )
                            changed = True
                        if changed:
                            sections = sorted(replacements.values(), key=lambda s: s.section)
                            missing = tuple(s for s in REQUIRED[village] if s not in replacements)
                            dates = {s.capture_at for s in sections}
                            warnings.append(
                                "Уровни поддерживаемых объектов дополнены API. Дата игрового состояния и активные улучшения API неизвестны; полный прогресс зданий требует свежего экспорта."
                            )
            projection = None
            context = None
            # Cross-village conditions use one real export, not a fabricated
            # merge of API/current rows with an older counterpart village.
            observations = {s.observation_id for s in sections}
            if (
                self.catalogue is not None
                and len(observations) == 1
                and len(dates) == 1
                and None not in dates
                and all(s.source == "export" and not s.conflicts for s in sections)
            ):
                source = await session.get(VillageObservation, next(iter(observations)))
                if source is not None and source.account_id == account.account_id:
                    peers = list(
                        (
                            await session.scalars(
                                select(VillageObservation)
                                .where(
                                    VillageObservation.account_id == account.account_id,
                                    VillageObservation.source_at == source.source_at,
                                )
                                .limit(6)
                            )
                        ).all()
                    )
                    context = ExportContext(
                        tuple(source.payload["records"]),
                        frozenset(source.payload["sections"]),
                        len(peers) <= 5
                        and all(p.payload["records"] == source.payload["records"] for p in peers)
                        and self.catalogue.applies(source.source_at),
                    )
            if self.catalogue is not None and hall is not None:
                calculation_pending = await session.scalar(
                    select(VillageObservation.id)
                    .where(
                        VillageObservation.account_id == account.account_id,
                        VillageObservation.source_at.is_not(None),
                        ~select(VillageCalculationPoint.observation_id)
                        .where(
                            VillageCalculationPoint.observation_id == VillageObservation.id,
                            VillageCalculationPoint.village == village,
                            VillageCalculationPoint.catalogue_version == self.catalogue.version,
                        )
                        .exists(),
                        func.jsonb_array_length(VillageObservation.payload["sections"]) > 0,
                    )
                    .limit(1)
                )
                if calculation_pending:
                    warnings.append(
                        "Расчётная история этой версии каталога ещё индексируется; месячные итоги пока неполные."
                    )
                async with self._calculations:
                    projection = await asyncio.to_thread(
                        project,
                        self.catalogue,
                        village,
                        hall,
                        tuple(r for s in sections for r in json.loads(s.records_json)),
                        frozenset(s.section for s in sections),
                        observation_consistent=(
                            not missing
                            and len(dates) == 1
                            and None not in dates
                            and not any(s.conflicts for s in sections)
                            and all(self.catalogue.applies(s.capture_at) for s in sections)
                        ),
                        context=context,
                        level_progress=True,
                    )
                warnings = [w for w in warnings if not w.startswith("Каталог не подтверждён:")]
                warnings.extend(projection.issues)
            if projection is not None and projection.seasonal is not None:
                warnings.extend("Сезонные объекты: " + w for w in projection.seasonal.issues)
            yield VillageView(
                account,
                village,
                hall,
                tuple(sections),
                missing,
                tuple(warnings),
                json.dumps(link.preferences, ensure_ascii=False, sort_keys=True),
                profile_json=profile_json,
                profile_checked_at=checked_at,
                profile_error=job.last_error if job and observation_id is None else None,
                catalogue_version=projection.catalogue_version if projection else None,
                exact_percent=percentage(projection.progress.exact_percent) if projection else None,
                full=projection.progress.full_selected_scope
                if projection and not projection.issues
                else None,
                projection=projection,
            )
