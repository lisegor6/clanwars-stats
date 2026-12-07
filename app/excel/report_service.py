from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.domain import AttackInput, WarStatistics


@dataclass(frozen=True)
class NormalReportRow:
    player_name: str
    town_hall: int | None
    player_tag: str
    map_position: int | None
    statistics: WarStatistics
    data_status: str


@dataclass(frozen=True)
class CWLReportRow:
    player_name: str
    town_hall: int | None
    player_tag: str
    map_position: int | None
    attack: AttackInput | None
    data_status: str = "UNKNOWN"


class ExcelReportService:
    def __init__(self, reports_dir: Path) -> None:
        self.reports_dir = reports_dir

    @staticmethod
    def _attack_values(attack: AttackInput | None) -> tuple[object, object, object]:
        if attack is None:
            return ("—", "—", "—")
        return (
            attack.destruction_percentage,
            attack.stars,
            attack.defender_town_hall if attack.defender_town_hall is not None else "—",
        )

    @staticmethod
    def _safe_text(value: str) -> str:
        """Keep API-provided names/tags from becoming spreadsheet formulas."""
        if value.startswith(("=", "+", "-", "@")):
            return f"'{value}"
        return value

    @staticmethod
    def _atomic_save(workbook: Workbook, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent, delete=False
        ) as handle:
            temporary = Path(handle.name)
        try:
            workbook.save(temporary)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def create_normal_report(
        self, filename: str, rows: list[NormalReportRow], *, metadata: dict | None = None
    ) -> tuple[Path, str]:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        path = self.reports_dir / filename
        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None
        sheet.title = "War Stats"
        headers = [
            "Никнейм",
            "ТХ",
            "Атака 1 %",
            "Атака 1 ⭐",
            "Атака 1 ТХ противника",
            "Атака 2 %",
            "Атака 2 ⭐",
            "Атака 2 ТХ противника",
            "Пропущенные атаки",
            "Плохие атаки",
            "Player Tag",
            "Map Position",
            "Total Stars",
            "Average %",
            "Data status",
        ]
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.alignment = Alignment(horizontal="center")
        for row in sorted(
            rows,
            key=lambda item: (item.map_position is None, item.map_position or 0, item.player_tag),
        ):
            first, second = (list(row.statistics.attacks) + [None, None])[:2]
            sheet.append(
                [
                    self._safe_text(row.player_name),
                    row.town_hall,
                    *self._attack_values(first),
                    *self._attack_values(second),
                    row.statistics.missed_attacks,
                    row.statistics.bad_attacks,
                    self._safe_text(row.player_tag),
                    row.map_position,
                    row.statistics.total_stars,
                    row.statistics.average_percentage,
                    self._safe_text(row.data_status),
                ]
            )
        for column, width in {
            "A": 24,
            "B": 8,
            "C": 12,
            "D": 12,
            "E": 23,
            "F": 12,
            "G": 12,
            "H": 23,
            "I": 20,
            "J": 16,
            "K": 16,
            "L": 14,
            "M": 14,
            "N": 14,
            "O": 16,
        }.items():
            sheet.column_dimensions[column].width = width
        self._metadata(workbook, metadata)
        self._atomic_save(workbook, path)
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def create_cwl_report(
        self, filename: str, rows: list[CWLReportRow], *, metadata: dict | None = None
    ) -> tuple[Path, str]:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        path = self.reports_dir / filename
        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None
        sheet.title = "CWL Stats"
        sheet.append(
            [
                "Никнейм",
                "ТХ",
                "ТХ противника",
                "Атака %",
                "Звёзды",
                "Player Tag",
                "Map Position",
                "Data status",
            ]
        )
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
        for row in sorted(
            rows,
            key=lambda item: (item.map_position is None, item.map_position or 0, item.player_tag),
        ):
            attack = row.attack
            sheet.append(
                [
                    self._safe_text(row.player_name),
                    row.town_hall,
                    attack.defender_town_hall if attack else "—",
                    attack.destruction_percentage if attack else "—",
                    attack.stars if attack else "—",
                    self._safe_text(row.player_tag),
                    row.map_position,
                    row.data_status,
                ]
            )
        for column in "ABCDEFGH":
            sheet.column_dimensions[column].width = 20
        self._metadata(workbook, metadata)
        self._atomic_save(workbook, path)
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    @classmethod
    def _metadata(cls, workbook: Workbook, metadata: dict | None) -> None:
        if metadata:
            sheet = workbook.create_sheet("Metadata")
            for key, value in sorted(metadata.items()):
                sheet.append([cls._safe_text(str(key)), cls._safe_text(str(value))])
            sheet.column_dimensions["A"].width = 24
            sheet.column_dimensions["B"].width = 70
