from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain import (
    AnalyticsSettings,
    AttackInput,
    BadAttackOperator,
    WarStatistics,
    calculate_war_statistics,
)
from app.excel.report_service import CWLReportRow, ExcelReportService, NormalReportRow
from app.models import (
    Attack,
    Clan,
    CWLAttack,
    CWLExcelReport,
    CWLWar,
    CWLWarMember,
    ExcelReport,
    War,
    WarMember,
)
from app.services.report_integrity import report_integrity

logger = logging.getLogger(__name__)


def source_revision(metadata: dict, rows: list) -> str:
    content = {"schema": 1, "metadata": metadata, "rows": [asdict(row) for row in rows]}
    return hashlib.sha256(
        json.dumps(content, sort_keys=True, default=str, ensure_ascii=False).encode()
    ).hexdigest()


def record_revision(
    report: ExcelReport | CWLExcelReport, revision: str, rows: list, metadata: dict
) -> None:
    report.source_revision = revision
    report.revision_history = [
        *(report.revision_history or []),
        {
            "source_revision": revision,
            "file_path": report.file_path,
            "file_name": report.file_name,
            "checksum": report.checksum,
            "generated_at": report.generated_at.isoformat() if report.generated_at else None,
            "rows": [asdict(row) for row in rows],
            "metadata": metadata,
        },
    ]


class ReportService:
    def __init__(self, session: AsyncSession, reports_dir: Path) -> None:
        self.session = session
        self.renderer = ExcelReportService(reports_dir)

    async def generate_normal(self, war: War, clan: Clan, *, force: bool = False) -> ExcelReport:
        existing = await self.session.scalar(
            select(ExcelReport).where(
                ExcelReport.war_id == war.id, ExcelReport.report_type == "NORMAL"
            )
        )
        members = (
            await self.session.scalars(select(WarMember).where(WarMember.war_id == war.id))
        ).all()
        attacks = (await self.session.scalars(select(Attack).where(Attack.war_id == war.id))).all()
        grouped: dict[str, list[AttackInput]] = {}
        for attack in attacks:
            grouped.setdefault(attack.attacker_tag, []).append(
                AttackInput(
                    attack.attack_order,
                    attack.stars,
                    attack.destruction_percentage,
                    attack.defender_town_hall,
                )
            )
        frozen_settings = war.analytics_settings_snapshot or clan.settings
        settings = AnalyticsSettings(
            float(frozen_settings.get("bad_attack_percentage_threshold", 50)),
            int(frozen_settings.get("bad_attack_stars_threshold", 1)),
            BadAttackOperator(frozen_settings.get("bad_attack_operator", "AND")),
        )
        rows = [
            NormalReportRow(
                member.player_name,
                member.town_hall,
                member.player_tag,
                member.map_position,
                calculate_war_statistics(
                    grouped.get(member.player_tag, ()), war.expected_attacks, settings
                ),
                war.data_completeness,
            )
            for member in sorted(members, key=lambda member: member.player_tag)
        ]
        revision = source_revision(
            {
                "war": war.external_war_id,
                "clan": clan.clan_tag,
                "end": war.end_time,
                "rules": asdict(settings),
                "expected": war.expected_attacks,
                "completeness": war.data_completeness,
            },
            rows,
        )
        if (
            existing
            and existing.source_revision == revision
            and await asyncio.to_thread(report_integrity, existing.file_path, existing.checksum)
            == "READY"
            and not force
        ):
            return existing
        date = war.end_time.strftime("%Y%m%d") if war.end_time else "unknown-date"
        suffix = f"{revision[:16]}-{uuid.uuid4().hex[:8]}"
        filename = f"ClanWarsStats_{clan.clan_tag.replace('#', '')}_{date}_{war.external_war_id[:12]}_{suffix}.xlsx"
        metadata = {
            "source_revision": revision,
            "data_completeness": war.data_completeness,
            "war_identity": war.external_war_id,
            "kind": "NORMAL",
            "end_time": war.end_time.isoformat() if war.end_time else "unknown",
        }
        path, checksum = self.renderer.create_normal_report(filename, rows, metadata=metadata)
        if existing is None:
            existing = ExcelReport(
                war_id=war.id,
                clan_id=clan.id,
                report_type="NORMAL",
                file_name=filename,
                file_path=str(path),
                checksum=checksum,
                generated_at=datetime.now(UTC),
            )
            self.session.add(existing)
        else:
            existing.file_path, existing.file_name, existing.checksum = (
                str(path),
                filename,
                checksum,
            )
            existing.generated_at = datetime.now(UTC)
        record_revision(existing, revision, rows, metadata)
        logger.info(
            "report_regenerated" if force else "report_generated",
            extra={"clan_id": clan.id, "war_id": war.id, "checksum": checksum},
        )
        return existing

    async def generate_cwl(self, war: CWLWar, clan: Clan, *, force: bool = False) -> CWLExcelReport:
        existing = await self.session.scalar(
            select(CWLExcelReport).where(
                CWLExcelReport.cwl_war_id == war.id, CWLExcelReport.report_type == "CWL"
            )
        )
        members = (
            await self.session.scalars(
                select(CWLWarMember).where(CWLWarMember.cwl_war_id == war.id)
            )
        ).all()
        attacks = (
            await self.session.scalars(select(CWLAttack).where(CWLAttack.cwl_war_id == war.id))
        ).all()
        by_player = {
            attack.attacker_tag: attack
            for attack in sorted(attacks, key=lambda item: item.attack_order)
        }
        rows = [
            CWLReportRow(
                member.player_name,
                member.town_hall,
                member.player_tag,
                member.map_position,
                AttackInput(
                    attack.attack_order,
                    attack.stars,
                    attack.destruction_percentage,
                    attack.defender_town_hall,
                )
                if (attack := by_player.get(member.player_tag))
                else None,
                war.data_completeness,
            )
            for member in sorted(members, key=lambda member: member.player_tag)
        ]
        revision = source_revision(
            {
                "war": war.war_tag,
                "clan": clan.clan_tag,
                "season": war.cwl_season_id,
                "round": war.round_index,
                "start": war.start_time,
                "end": war.end_time,
                "team": war.team_size,
                "completeness": war.data_completeness,
            },
            rows,
        )
        if (
            existing
            and existing.source_revision == revision
            and await asyncio.to_thread(report_integrity, existing.file_path, existing.checksum)
            == "READY"
            and not force
        ):
            return existing
        filename = f"ClanWarsStats_CWL_{clan.clan_tag.replace('#', '')}_{war.war_tag.replace('#', '')}_{revision[:16]}-{uuid.uuid4().hex[:8]}.xlsx"
        metadata = {
            "source_revision": revision,
            "data_completeness": war.data_completeness,
            "war_identity": war.war_tag,
            "kind": "CWL",
            "round": war.round_index,
        }
        path, checksum = self.renderer.create_cwl_report(filename, rows, metadata=metadata)
        if existing is None:
            existing = CWLExcelReport(
                cwl_war_id=war.id,
                clan_id=clan.id,
                report_type="CWL",
                file_name=filename,
                file_path=str(path),
                checksum=checksum,
                generated_at=datetime.now(UTC),
            )
            self.session.add(existing)
        else:
            existing.file_path, existing.file_name, existing.checksum = (
                str(path),
                filename,
                checksum,
            )
            existing.generated_at = datetime.now(UTC)
        record_revision(existing, revision, rows, metadata)
        logger.info(
            "cwl_report_regenerated" if force else "cwl_report_generated",
            extra={"clan_id": clan.id, "cwl_war_id": war.id, "checksum": checksum},
        )
        return existing

    def restore_normal_revision(self, report: ExcelReport, payload: dict) -> dict | None:
        """Restore exactly pinned facts, never today's facts under an old caption."""
        revision = next(
            (
                entry
                for entry in reversed(report.revision_history or [])
                if entry.get("source_revision") == payload.get("source_revision")
                and entry.get("rows") is not None
            ),
            None,
        )
        if revision is None:
            return None
        rows = []
        for saved in revision["rows"]:
            row = dict(saved)
            statistics = dict(row.pop("statistics"))
            statistics["attacks"] = tuple(AttackInput(**attack) for attack in statistics["attacks"])
            rows.append(NormalReportRow(**row, statistics=WarStatistics(**statistics)))
        filename = f"{Path(revision['file_name']).stem}-restore-{uuid.uuid4().hex[:8]}.xlsx"
        path, checksum = self.renderer.create_normal_report(
            filename, rows, metadata=revision.get("metadata")
        )
        restored = {**payload, "file_path": str(path), "file_name": filename, "checksum": checksum}
        report.revision_history = [
            *(report.revision_history or []),
            {
                **revision,
                "file_path": str(path),
                "file_name": filename,
                "checksum": checksum,
                "generated_at": datetime.now(UTC).isoformat(),
                "restored": True,
            },
        ]
        # Logical current report points to the restored version only if still current.
        if report.source_revision == payload.get("source_revision"):
            report.file_path, report.file_name, report.checksum = str(path), filename, checksum
            report.generated_at = datetime.now(UTC)
        return restored
