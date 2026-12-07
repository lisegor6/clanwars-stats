from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditEvent,
    Clan,
    CWLExcelReport,
    CWLWar,
    ExcelReport,
    OutboxDelivery,
    OutboxMessage,
    War,
)
from app.services.analytics_service import WarAnalyticsService
from app.services.outbox_service import OutboxService
from app.services.report_service import ReportService


class MaintenanceService:
    def __init__(self, session: AsyncSession, reports_dir: Path) -> None:
        self.session = session
        self.reports_dir = reports_dir

    async def rebuild_statistics(
        self, clan_id: int, *, actor_telegram_user_id: int | None, dry_run: bool
    ) -> int:
        clan = await self.session.get(Clan, clan_id)
        if not clan:
            raise ValueError("Unknown clan")
        war_ids = list(
            (
                await self.session.scalars(
                    select(War.id).where(War.clan_id == clan_id, War.state == "warEnded")
                )
            ).all()
        )
        if dry_run:
            return len(war_ids)
        analytics = WarAnalyticsService(self.session)
        for war_id in war_ids:
            war = await self.session.get(War, war_id)
            if war:
                await analytics.rebuild_war(war, clan)
        self.session.add(
            AuditEvent(
                clan_id=clan_id,
                actor_telegram_user_id=actor_telegram_user_id,
                event_type="STATISTICS_REBUILT",
                details={"war_count": len(war_ids)},
            )
        )
        return len(war_ids)

    async def regenerate_normal_report(
        self,
        report_id: int,
        *,
        actor_telegram_user_id: int | None,
        dry_run: bool,
        requeue: bool,
    ) -> ExcelReport:
        report = await self.session.get(ExcelReport, report_id)
        if not report:
            raise ValueError("Unknown normal report")
        if dry_run:
            return report
        war = await self.session.get(War, report.war_id)
        clan = await self.session.get(Clan, report.clan_id)
        if not war or not clan:
            raise ValueError("Report references missing war/clan")
        regenerated = await ReportService(self.session, self.reports_dir).generate_normal(
            war, clan, force=True
        )
        self.session.add(
            AuditEvent(
                clan_id=clan.id,
                actor_telegram_user_id=actor_telegram_user_id,
                event_type="NORMAL_REPORT_REGENERATED",
                details={"report_id": report.id, "checksum": regenerated.checksum},
            )
        )
        if requeue:
            job = await self.session.scalar(
                select(OutboxMessage).where(OutboxMessage.excel_report_id == report.id)
            )
            if job:
                await OutboxService(self.session).reserve_report(
                    regenerated,
                    clan,
                    f"КВ завершена: {war.clan_name} — {war.opponent_name}.\nДанные: {war.data_completeness}. Excel восстановлен из БД.",
                )
            await self._requeue_report(report.id)
        return regenerated

    async def regenerate_cwl_report(
        self,
        report_id: int,
        *,
        actor_telegram_user_id: int | None,
        dry_run: bool,
    ) -> CWLExcelReport:
        report = await self.session.get(CWLExcelReport, report_id)
        if not report:
            raise ValueError("Unknown CWL report")
        if dry_run:
            return report
        war = await self.session.get(CWLWar, report.cwl_war_id)
        clan = await self.session.get(Clan, report.clan_id)
        if not war or not clan:
            raise ValueError("Report references missing CWL war/clan")
        regenerated = await ReportService(self.session, self.reports_dir).generate_cwl(
            war, clan, force=True
        )
        self.session.add(
            AuditEvent(
                clan_id=clan.id,
                actor_telegram_user_id=actor_telegram_user_id,
                event_type="CWL_REPORT_REGENERATED",
                details={"report_id": report.id, "checksum": regenerated.checksum},
            )
        )
        return regenerated

    async def _requeue_report(self, report_id: int) -> None:
        job = await self.session.scalar(
            select(OutboxMessage).where(OutboxMessage.excel_report_id == report_id)
        )
        if not job or job.status in {"SENT", "DEAD", "CANCELLED", "EXPIRED"}:
            return
        now = datetime.now(UTC)
        job.status = "PENDING"
        job.next_attempt_at = now
        job.last_error = None
        await self.session.execute(
            update(OutboxDelivery)
            .where(
                OutboxDelivery.outbox_message_id == job.id,
                OutboxDelivery.status.in_(("FAILED_RETRYABLE", "FAILED")),
            )
            .values(status="PENDING", next_attempt_at=now, last_error=None)
        )
