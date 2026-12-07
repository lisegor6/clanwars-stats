from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramEntityTooLarge,
    TelegramForbiddenError,
    TelegramMigrateToChat,
    TelegramNetworkError,
    TelegramNotFound,
    TelegramRetryAfter,
    TelegramServerError,
    TelegramUnauthorizedError,
)
from aiogram.types import FSInputFile
from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import (
    AdminUser,
    Clan,
    ClanAdmin,
    ExcelReport,
    Notification,
    OutboxDelivery,
    OutboxMessage,
    War,
)
from app.services.report_integrity import report_integrity
from app.services.report_service import ReportService

logger = logging.getLogger(__name__)
TERMINAL_DELIVERY_STATES = {"SENT", "DEAD", "CANCELLED", "EXPIRED"}
RETRYABLE_JOB_STATES = {"PENDING", "FAILED_RETRYABLE", "BLOCKED", "FAILED"}
MAX_UNKNOWN_ATTEMPTS = 5


@dataclass(frozen=True)
class RecipientTarget:
    chat_id: int
    recipient_type: str
    admin_user_id: int | None = None


class OutboxService:
    """Persist external side-effect intent before any Telegram request."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def reserve(
        self,
        clan_id: int,
        kind: str,
        idempotency_key: str,
        payload: dict,
        *,
        war_id: int | None = None,
        excel_report_id: int | None = None,
    ) -> OutboxMessage | None:
        clan = await self.session.get(Clan, clan_id)
        if clan:
            targets = await OutboxWorker._targets(self.session, clan)
            payload = dict(payload)
            payload["recipients"] = [
                {
                    "chat_id": target.chat_id,
                    "recipient_type": target.recipient_type,
                    "admin_user_id": target.admin_user_id,
                }
                for target in targets
            ]
        row = OutboxMessage(
            clan_id=clan_id,
            war_id=war_id,
            excel_report_id=excel_report_id,
            kind=kind,
            idempotency_key=idempotency_key,
            payload=payload,
            status="PENDING",
            next_attempt_at=datetime.now(UTC),
        )
        try:
            async with self.session.begin_nested():
                self.session.add(row)
                await self.session.flush()
            return row
        except IntegrityError:
            return None

    async def reserve_report(
        self, report: ExcelReport, clan: Clan, caption: str
    ) -> OutboxMessage | None:
        # A freshly rendered report may only be pending in this transaction.
        # Its stable database id is part of both the FK and idempotency key.
        await self.session.flush()
        payload = {
            "caption": caption,
            "file_path": report.file_path,
            "file_name": report.file_name,
            "checksum": report.checksum,
            "source_revision": report.source_revision,
        }
        existing = await self.session.scalar(
            select(OutboxMessage)
            .where(OutboxMessage.idempotency_key == f"normal-report:{report.id}")
            .with_for_update()
        )
        if existing:
            # A claim pins its own immutable payload; SENT rows are never requeued.
            if existing.status not in {"SENT", "DEAD", "CANCELLED", "EXPIRED"}:
                existing.payload = {**existing.payload, **payload}
            return existing
        return await self.reserve(
            clan.id,
            "NORMAL_REPORT",
            f"normal-report:{report.id}",
            payload,
            war_id=report.war_id,
            excel_report_id=report.id,
        )


class OutboxWorker:
    def __init__(self, factory: async_sessionmaker, bot: Bot, reports_dir: Path) -> None:
        self.factory = factory
        self.bot = bot
        self.reports_dir = reports_dir

    async def deliver_pending(self, limit: int = 50) -> int:
        now = datetime.now(UTC)
        async with self.factory() as session:
            job_ids = list(
                (
                    await session.scalars(
                        select(OutboxMessage.id)
                        .where(
                            or_(
                                OutboxMessage.status.in_(RETRYABLE_JOB_STATES),
                                (OutboxMessage.status == "SENDING")
                                & (OutboxMessage.updated_at < now - timedelta(minutes=5)),
                            ),
                            or_(
                                OutboxMessage.next_attempt_at.is_(None),
                                OutboxMessage.next_attempt_at <= now,
                            ),
                        )
                        .order_by(OutboxMessage.created_at)
                        .limit(limit)
                    )
                ).all()
            )
        completed = 0
        for job_id in job_ids:
            try:
                if await self._deliver_one(job_id):
                    completed += 1
            except Exception:
                logger.exception("outbox_job_unexpected_failure", extra={"job_id": job_id})
        return completed

    async def _deliver_one(self, job_id: int) -> bool:
        now = datetime.now(UTC)
        async with self.factory() as session:
            job = await session.scalar(
                select(OutboxMessage)
                .where(OutboxMessage.id == job_id)
                .with_for_update(skip_locked=True)
            )
            if not job or job.status in {"SENT", "DEAD", "CANCELLED", "EXPIRED", "PARTIALLY_SENT"}:
                return False
            if job.status == "SENDING" and job.updated_at >= now - timedelta(minutes=5):
                return False
            clan = await session.get(Clan, job.clan_id)
            if not clan:
                job.status, job.last_error, job.next_attempt_at = "DEAD", "Клан удалён.", None
                await session.commit()
                return False
            deliveries = list(
                (
                    await session.scalars(
                        select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == job.id)
                    )
                ).all()
            )
            if not deliveries:
                # New jobs capture destinations at reservation, legacy jobs capture once.
                targets = (
                    [RecipientTarget(**target) for target in job.payload.get("recipients", [])]
                    if "recipients" in job.payload
                    else await self._targets(session, clan)
                )
                deliveries = [
                    OutboxDelivery(
                        outbox_message_id=job.id,
                        telegram_chat_id=target.chat_id,
                        recipient_type=target.recipient_type,
                        admin_user_id=target.admin_user_id,
                        status="PENDING",
                        next_attempt_at=now,
                    )
                    for target in targets
                ]
                session.add_all(deliveries)
                await session.flush()
            if not deliveries:
                reason = await self._reminder_expiry(session, job)
                if reason:
                    job.status, job.next_attempt_at, job.last_error = "EXPIRED", None, reason
                    await session.commit()
                    return False
                job.status = "BLOCKED"
                job.last_error = "Не настроено назначение доставки."
                job.next_attempt_at = now + timedelta(minutes=5)
                await session.commit()
                return False
            job.status = "SENDING"
            job.attempts += 1
            job.next_attempt_at = now + timedelta(minutes=5)
            delivery_ids = [delivery.id for delivery in deliveries]
            await session.commit()

        for delivery_id in delivery_ids:
            await self._deliver_recipient(job_id, delivery_id)
        return await self._aggregate_job(job_id)

    async def _admin_still_authorized(
        self, session: AsyncSession, job: OutboxMessage, delivery: OutboxDelivery
    ) -> bool:
        if delivery.recipient_type == "GROUP":
            clan = await session.get(Clan, job.clan_id)
            return bool(
                clan
                and clan.notification_chat_id == delivery.telegram_chat_id
                and delivery.telegram_chat_id < 0
                and clan.settings.get("notification_destination") == "group"
            )
        if delivery.recipient_type != "ADMIN_DM":
            return False
        if delivery.admin_user_id is None:
            return False
        return bool(
            await session.scalar(
                select(ClanAdmin.id)
                .join(AdminUser, AdminUser.id == ClanAdmin.admin_user_id)
                .where(
                    ClanAdmin.clan_id == job.clan_id,
                    ClanAdmin.admin_user_id == delivery.admin_user_id,
                    AdminUser.is_active.is_(True),
                )
            )
        )

    async def _ensure_report_file(
        self, job_id: int, delivery_id: int | None = None, *, claim_token: str | None = None
    ) -> bool:
        async with self.factory() as session:
            job = await session.get(OutboxMessage, job_id)
            if not job or job.kind != "NORMAL_REPORT" or not job.excel_report_id:
                return True
            report = await session.get(ExcelReport, job.excel_report_id)
            delivery = (
                await session.scalar(
                    select(OutboxDelivery).where(OutboxDelivery.id == delivery_id).with_for_update()
                )
                if delivery_id
                else None
            )
            if claim_token and (
                not delivery or delivery.claim_token != claim_token or delivery.status != "SENDING"
            ):
                return False
            pinned = (
                delivery.report_payload if delivery and delivery.report_payload else job.payload
            )
            if (
                report_integrity(
                    pinned.get("file_path", ""),
                    pinned.get("checksum") or (report.checksum if report else None),
                )
                == "READY"
            ):
                return True
            if not report:
                return False
            restored = ReportService(session, self.reports_dir).restore_normal_revision(
                report, pinned
            )
            if restored:
                if delivery:
                    delivery.report_payload = restored
                if job.payload.get("source_revision") == pinned.get("source_revision"):
                    job.payload = restored
                await session.commit()
                return True
            war = await session.get(War, report.war_id)
            clan = await session.get(Clan, report.clan_id)
            if not war or not clan:
                return False
            if (
                pinned.get("source_revision")
                and pinned["source_revision"] != report.source_revision
            ):
                # Never silently replace a claimed historical revision with current facts.
                return False
            rebuilt = await ReportService(session, self.reports_dir).generate_normal(
                war, clan, force=True
            )
            payload = dict(job.payload)
            payload.update(
                file_path=rebuilt.file_path,
                file_name=rebuilt.file_name,
                checksum=rebuilt.checksum,
                source_revision=rebuilt.source_revision,
                caption=f"Восстановленный отчёт КВ: {war.clan_name} — {war.opponent_name}.\nДанные: {war.data_completeness}. Legacy-файл недоступен; версия восстановлена из сохранённых фактов БД.",
            )
            job.payload = payload
            if delivery:
                delivery.report_payload = {
                    **pinned,
                    **{
                        key: payload[key]
                        for key in (
                            "file_path",
                            "file_name",
                            "checksum",
                            "source_revision",
                            "caption",
                        )
                    },
                }
            await session.commit()
            logger.info(
                "report_regenerated_for_delivery",
                extra={"job_id": job.id, "clan_id": clan.id, "report_id": report.id},
            )
            return Path(rebuilt.file_path).is_file()

    async def _deliver_recipient(self, job_id: int, delivery_id: int) -> None:
        now = datetime.now(UTC)
        claim_token = str(uuid.uuid4())
        async with self.factory() as session:
            delivery = await session.scalar(
                select(OutboxDelivery)
                .where(OutboxDelivery.id == delivery_id)
                .with_for_update(skip_locked=True)
            )
            if not delivery or delivery.status in TERMINAL_DELIVERY_STATES:
                return
            if delivery.next_attempt_at and delivery.next_attempt_at > now:
                return
            if delivery.status == "SENDING" and delivery.lease_until and delivery.lease_until > now:
                return
            job = await session.get(OutboxMessage, job_id)
            if not job:
                return
            if not await self._admin_still_authorized(session, job, delivery):
                delivery.status = "CANCELLED"
                delivery.last_error = "Доступ к клану отозван до отправки."
                delivery.next_attempt_at = None
                await session.commit()
                logger.info(
                    "outbox_recipient_cancelled",
                    extra={"job_id": job_id, "delivery_id": delivery_id},
                )
                return
            delivery.status = "SENDING"
            delivery.claim_token = claim_token
            delivery.lease_until = now + timedelta(minutes=2)
            delivery.attempts += 1
            if job.kind == "NORMAL_REPORT":
                delivery.report_payload = dict(job.payload)
            await session.commit()

        logger.info(
            "outbox_recipient_claimed",
            extra={
                "job_id": job_id,
                "delivery_id": delivery_id,
                "clan_id": job.clan_id,
                "claim_id": claim_token,
            },
        )

        if not await self._ensure_report_file(job_id, delivery_id, claim_token=claim_token):
            await self._mark_delivery(
                delivery_id,
                "DEAD",
                "Файл отчёта невозможно восстановить из БД.",
                None,
                claim_token=claim_token,
            )
            return

        # A short per-clan dispatch lock is shared with revoke/destination changes.
        # It covers final authorization through the bounded Telegram request, never rendering.
        async with self.factory() as gate:
            job = await gate.get(OutboxMessage, job_id)
            if not job:
                return
            await gate.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": 2000000000 + job.clan_id}
            )
            delivery = await gate.scalar(
                select(OutboxDelivery)
                .where(OutboxDelivery.id == delivery_id)
                .with_for_update(skip_locked=True)
            )
            if (
                not delivery
                or delivery.status != "SENDING"
                or delivery.claim_token != claim_token
                or not delivery.lease_until
                or delivery.lease_until <= datetime.now(UTC)
            ):
                return
            if not await self._admin_still_authorized(gate, job, delivery):
                delivery.status, delivery.next_attempt_at, delivery.claim_token = (
                    "CANCELLED",
                    None,
                    None,
                )
                delivery.last_error = "Recipient access/destination changed before dispatch."
                await gate.commit()
                return
            reason = await self._reminder_expiry(gate, job)
            if reason:
                delivery.status, delivery.next_attempt_at, delivery.claim_token = (
                    "EXPIRED",
                    None,
                    None,
                )
                delivery.last_error = reason
                await gate.commit()
                return
            chat_id, payload, kind = (
                delivery.telegram_chat_id,
                delivery.report_payload or job.payload,
                job.kind,
            )
            # Protect an almost-expired claim throughout the bounded network call.
            delivery.lease_until = datetime.now(UTC) + timedelta(minutes=2)
            await gate.flush()
            try:
                async with asyncio.timeout(30):
                    if kind == "NORMAL_REPORT":
                        await self.bot.send_document(
                            chat_id,
                            FSInputFile(payload["file_path"], filename=payload["file_name"]),
                            caption=payload["caption"],
                        )
                    else:
                        await self.bot.send_message(chat_id, payload["text"])
            except (TelegramAPIError, OSError, TimeoutError) as exc:
                send_error: Exception | None = exc
            else:
                send_error = None
                delivery.status = "SENT"
                delivery.sent_at = datetime.now(UTC)
                delivery.next_attempt_at = None
                delivery.last_error = None
                delivery.claim_token, delivery.lease_until = None, None
            await gate.commit()
        try:
            if send_error is not None:
                raise send_error
        except TelegramMigrateToChat as exc:
            await self._mark_delivery(
                delivery_id,
                "DEAD",
                f"Telegram group migrated to {exc.migrate_to_chat_id}; authorize new destination with /set_group.",
                None,
                claim_token=claim_token,
            )
        except TelegramRetryAfter as exc:
            await self._mark_delivery(
                delivery_id,
                "FAILED_RETRYABLE",
                "Telegram flood control.",
                datetime.now(UTC) + timedelta(seconds=max(1, exc.retry_after)),
                claim_token=claim_token,
            )
        except (
            TelegramForbiddenError,
            TelegramNotFound,
            TelegramUnauthorizedError,
            TelegramBadRequest,
            TelegramEntityTooLarge,
        ) as exc:
            await self._mark_delivery(
                delivery_id, "DEAD", str(exc)[:500], None, claim_token=claim_token
            )
        except (TelegramNetworkError, TelegramServerError, OSError) as exc:
            await self._schedule_retry(delivery_id, str(exc), claim_token=claim_token)
        except TelegramAPIError as exc:
            await self._schedule_retry(
                delivery_id, str(exc), bounded_unknown=True, claim_token=claim_token
            )
        except TimeoutError as exc:
            await self._schedule_retry(delivery_id, str(exc), claim_token=claim_token)
        else:
            await self._mark_delivery(
                delivery_id, "SENT", None, None, sent=True, claim_token=claim_token
            )

    async def _schedule_retry(
        self,
        delivery_id: int,
        error: str,
        *,
        bounded_unknown: bool = False,
        claim_token: str | None = None,
    ) -> None:
        async with self.factory() as session:
            delivery = await session.scalar(
                select(OutboxDelivery).where(OutboxDelivery.id == delivery_id).with_for_update()
            )
            if (
                not delivery
                or delivery.status in TERMINAL_DELIVERY_STATES
                or (claim_token and delivery.claim_token != claim_token)
            ):
                return
            delivery.claim_token, delivery.lease_until = None, None
            if bounded_unknown and delivery.attempts >= MAX_UNKNOWN_ATTEMPTS:
                delivery.status = "DEAD"
                delivery.next_attempt_at = None
            else:
                delivery.status = "FAILED_RETRYABLE"
                seconds = min(300, 2 ** min(delivery.attempts, 8)) + (delivery.id % 7)
                delivery.next_attempt_at = datetime.now(UTC) + timedelta(seconds=seconds)
            delivery.last_error = error[:500]
            await session.commit()
        logger.warning("outbox_recipient_retry", extra={"delivery_id": delivery_id})

    async def _mark_delivery(
        self,
        delivery_id: int,
        status: str,
        error: str | None,
        next_attempt_at: datetime | None,
        *,
        sent: bool = False,
        claim_token: str | None = None,
    ) -> None:
        async with self.factory() as session:
            delivery = await session.scalar(
                select(OutboxDelivery).where(OutboxDelivery.id == delivery_id).with_for_update()
            )
            if (
                not delivery
                or delivery.status in TERMINAL_DELIVERY_STATES
                or (claim_token and delivery.claim_token != claim_token)
            ):
                return
            delivery.claim_token, delivery.lease_until = None, None
            delivery.status = status
            delivery.last_error = error
            delivery.next_attempt_at = next_attempt_at
            if sent:
                delivery.sent_at = datetime.now(UTC)
            await session.commit()
        logger.info(
            "outbox_recipient_state",
            extra={
                "delivery_id": delivery_id,
                "job_id": delivery.outbox_message_id,
                "status": status,
                "claim_id": claim_token,
            },
        )

    async def _aggregate_job(self, job_id: int) -> bool:
        async with self.factory() as session:
            job = await session.get(OutboxMessage, job_id)
            if not job:
                return False
            deliveries = list(
                (
                    await session.scalars(
                        select(OutboxDelivery).where(OutboxDelivery.outbox_message_id == job_id)
                    )
                ).all()
            )
            states = {delivery.status for delivery in deliveries}
            sent_count = sum(delivery.status == "SENT" for delivery in deliveries)
            retry_dates = [
                delivery.next_attempt_at
                for delivery in deliveries
                if delivery.status not in TERMINAL_DELIVERY_STATES
                and delivery.next_attempt_at is not None
            ]
            all_terminal = all(
                delivery.status in TERMINAL_DELIVERY_STATES for delivery in deliveries
            )
            if states == {"SENT"}:
                job.status = "SENT"
                job.sent_at = datetime.now(UTC)
                job.last_error = None
                job.next_attempt_at = None
            elif all_terminal and sent_count:
                job.status = "PARTIALLY_SENT"
                job.sent_at = datetime.now(UTC)
                job.last_error = "Часть получателей недоступна или отозвана."
                job.next_attempt_at = None
            elif all_terminal:
                job.status = "EXPIRED" if "EXPIRED" in states else "DEAD"
                job.last_error = "Нет получателей, которым удалось доставить сообщение."
                job.next_attempt_at = None
            else:
                job.status = "FAILED_RETRYABLE"
                job.last_error = "Есть получатели, ожидающие повторной попытки."
                job.next_attempt_at = min(retry_dates) if retry_dates else datetime.now(UTC)

            if sent_count and job.excel_report_id:
                report = await session.get(ExcelReport, job.excel_report_id)
                if report:
                    report.delivered_at = job.sent_at or datetime.now(UTC)
            if job.kind == "WAR_REMINDER" and job.war_id:
                notification = await session.scalar(
                    select(Notification).where(
                        Notification.war_id == job.war_id,
                        Notification.notification_type == job.payload.get("notification_type"),
                    )
                )
                if notification:
                    notification.status = job.status
                    if sent_count:
                        notification.sent_at = job.sent_at or datetime.now(UTC)
            await session.commit()
            return job.status == "SENT"

    async def _reminder_expiry(self, session: AsyncSession, job: OutboxMessage) -> str | None:
        if job.kind != "WAR_REMINDER":
            return None
        war = await session.get(War, job.war_id) if job.war_id else None
        if not war or war.clan_id != job.clan_id or war.state != "inWar" or war.abandoned_at:
            return "War inactive or unknown."
        now = datetime.now(UTC)
        try:
            expiry = datetime.fromisoformat(job.payload["expires_at"])
            snapshot = datetime.fromisoformat(job.payload["snapshot_at"])
        except (KeyError, TypeError, ValueError):
            return "Reminder has no verified expiry metadata."
        if not war.end_time or war.end_time <= now or expiry <= now:
            return "Reminder window expired."
        if not war.last_snapshot_at or war.last_snapshot_at != snapshot:
            return "War snapshot superseded; reminder roster stale."
        newer = await session.scalar(
            select(OutboxMessage.id).where(
                OutboxMessage.war_id == war.id,
                OutboxMessage.kind == "WAR_REMINDER",
                OutboxMessage.id > job.id,
                OutboxMessage.status.not_in(("DEAD", "CANCELLED", "EXPIRED")),
            )
        )
        return "Reminder superseded by newer threshold." if newer else None

    @staticmethod
    async def _targets(session: AsyncSession, clan: Clan) -> list[RecipientTarget]:
        if clan.settings.get("notification_destination", "admins") == "group":
            return (
                [RecipientTarget(clan.notification_chat_id, "GROUP")]
                if clan.notification_chat_id
                else []
            )
        rows = (
            await session.execute(
                select(AdminUser.id, AdminUser.telegram_user_id)
                .join(ClanAdmin, ClanAdmin.admin_user_id == AdminUser.id)
                .where(ClanAdmin.clan_id == clan.id, AdminUser.is_active.is_(True))
                .order_by(AdminUser.id)
            )
        ).all()
        return [RecipientTarget(row.telegram_user_id, "ADMIN_DM", row.id) for row in rows]
