from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select, text

from app.config import Settings
from app.db import create_session_factory
from app.models import Clan
from app.services.authorization_service import AuthorizationService
from app.services.maintenance_service import MaintenanceService


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="ClanWars Stats deterministic maintenance")
    sub = root.add_subparsers(dest="command", required=True)
    sub.add_parser("preflight", help="Read-only validation before published legacy migrations")
    rebuild = sub.add_parser("rebuild-stats")
    rebuild.add_argument("--clan-tag", required=True)
    rebuild.add_argument("--apply", action="store_true", help="Without this flag: dry run")
    normal = sub.add_parser("regenerate-normal")
    normal.add_argument("--report-id", required=True, type=int)
    normal.add_argument("--apply", action="store_true")
    normal.add_argument("--requeue", action="store_true")
    cwl = sub.add_parser("regenerate-cwl")
    cwl.add_argument("--report-id", required=True, type=int)
    cwl.add_argument("--apply", action="store_true")
    role = sub.add_parser("operator-role")
    role.add_argument("--telegram-id", required=True, type=int)
    role.add_argument("--role", required=True, choices=("on", "off"))
    role.add_argument("--apply", action="store_true")
    return root


async def run(args: argparse.Namespace) -> None:
    settings = Settings()  # type: ignore[call-arg]  # Values are loaded from the environment.
    factory = create_session_factory(settings)
    async with factory() as session:
        service = MaintenanceService(session, settings.reports_dir)
        if args.command == "preflight":
            invalid = await session.execute(
                text("""SELECT id, clan_tag FROM clans WHERE
                (settings ? 'owner_telegram_user_id' AND COALESCE(settings->>'owner_telegram_user_id','') <> '' AND NOT COALESCE(settings->>'owner_telegram_user_id','') ~ '^[0-9]{1,18}$') OR
                (settings ? 'minimum_participating_wars' AND NOT COALESCE(settings->>'minimum_participating_wars','') ~ '^[0-9]{1,8}$')""")
            )
            rows = invalid.all()
            if rows:
                raise SystemExit(
                    f"Unsafe legacy settings in clan IDs {[row.id for row in rows]}; do not migrate before reviewed repair"
                )
            print("preflight=OK (read-only)")
            return
        elif args.command == "operator-role":
            if args.role == "off" and args.telegram_id in settings.bootstrap_admin_ids:
                raise SystemExit(
                    "Remove this ID from INITIAL_ADMIN_IDS first; bootstrap would restore the role"
                )
            await AuthorizationService(session).set_global_operator(
                args.telegram_id, args.role == "on", dry_run=not args.apply
            )
            print(
                f"operator={args.telegram_id} role={args.role} mode={'apply' if args.apply else 'dry-run'}"
            )
        elif args.command == "rebuild-stats":
            clan = await session.scalar(select(Clan).where(Clan.clan_tag == args.clan_tag.upper()))
            if not clan:
                raise SystemExit("Clan not found")
            count = await service.rebuild_statistics(
                clan.id, actor_telegram_user_id=None, dry_run=not args.apply
            )
            print(f"wars={count} mode={'apply' if args.apply else 'dry-run'}")
        elif args.command == "regenerate-normal":
            normal_report = await service.regenerate_normal_report(
                args.report_id,
                actor_telegram_user_id=None,
                dry_run=not args.apply,
                requeue=args.requeue,
            )
            print(f"report={normal_report.id} mode={'apply' if args.apply else 'dry-run'}")
        else:
            cwl_report = await service.regenerate_cwl_report(
                args.report_id, actor_telegram_user_id=None, dry_run=not args.apply
            )
            print(f"report={cwl_report.id} mode={'apply' if args.apply else 'dry-run'}")
        if args.apply:
            await session.commit()


if __name__ == "__main__":
    asyncio.run(run(parser().parse_args()))
