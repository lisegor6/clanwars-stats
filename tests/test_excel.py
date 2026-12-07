import pytest

from app.domain import AnalyticsSettings, AttackInput, calculate_war_statistics
from app.excel.report_service import CWLReportRow, ExcelReportService, NormalReportRow


def test_normal_excel_uses_em_dash_for_missing_attack(tmp_path):
    stats = calculate_war_statistics([AttackInput(1, 1, 50, 16)], 2, AnalyticsSettings())
    path, checksum = ExcelReportService(tmp_path).create_normal_report(
        "war.xlsx", [NormalReportRow("Player", 16, "#P", 1, stats, "COMPLETE")]
    )
    from openpyxl import load_workbook

    sheet = load_workbook(path).active
    assert checksum and sheet[2][5].value == "—" and sheet[2][6].value == "—"


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@"])
def test_excel_escapes_formula_like_player_names(tmp_path, prefix):
    stats = calculate_war_statistics([], 2, AnalyticsSettings())
    path, _ = ExcelReportService(tmp_path).create_normal_report(
        "safe.xlsx",
        [NormalReportRow(f'{prefix}HYPERLINK("bad")', 16, "+123", 1, stats, "COMPLETE")],
    )
    from openpyxl import load_workbook

    sheet = load_workbook(path, data_only=False).active
    assert sheet["A2"].data_type == "s"
    assert sheet["A2"].value.startswith(f"'{prefix}")
    assert sheet["K2"].value == "'+123"


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@"])
def test_cwl_excel_escapes_every_api_text_cell(tmp_path, prefix):
    path, _ = ExcelReportService(tmp_path).create_cwl_report(
        "safe-cwl.xlsx",
        [CWLReportRow(f"{prefix}CMD", 16, f"{prefix}TAG", 1, None)],
    )
    from openpyxl import load_workbook

    sheet = load_workbook(path, data_only=False).active
    assert sheet["A2"].data_type == "s" and sheet["A2"].value == f"'{prefix}CMD"
    assert sheet["F2"].data_type == "s" and sheet["F2"].value == f"'{prefix}TAG"
