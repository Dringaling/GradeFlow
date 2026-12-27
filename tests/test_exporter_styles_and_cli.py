"""Regression tests for section color/width preservation and non-prompting 'all' check."""

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter

from gradeflow.calculator import CalculatedCourseCell, CalculatedStudentRow, ClassReport
from gradeflow.cli import handle_all
from gradeflow.config import ClassConfig, OutputConfig
from gradeflow.exporter import export_class_report


def _make_colored_template(path: Path) -> Path:
    """Create a template with distinct HK1 (green), HK2 (peach), and summary fills + widths."""
    wb = Workbook()
    ws = wb.active
    ws.title = "TEMPLATE"

    green = PatternFill(start_color="FFC2D69B", end_color="FFC2D69B", fill_type="solid")
    peach = PatternFill(start_color="FFFBD4B4", end_color="FFFBD4B4", fill_type="solid")
    none_fill = PatternFill(fill_type=None)

    ws.cell(1, 1, "Bộ Y tế")
    ws.merge_cells("A1:C1")
    ws.cell(1, 7, "{{display_title}}")
    ws.merge_cells("G1:O1")
    ws.cell(2, 1, "Trường ĐH Y")
    ws.merge_cells("A2:C2")
    ws.cell(2, 7, "{{cohort_label}}")
    ws.merge_cells("G2:O2")

    for idx, label in enumerate(["TT", "Mã SV", "Họ và tên", "Tổ", "Lớp", "Ngày sinh"], start=1):
        ws.cell(4, idx, label)

    ws.cell(4, 7, "{{hk1_course}}").fill = green
    ws.merge_cells("G4:H4")
    ws.cell(4, 9, "{{hk2_course}}").fill = peach
    ws.merge_cells("I4:J4")
    ws.cell(4, 11, "{{no_gpa_course}}").fill = peach
    ws.merge_cells("K4:L4")
    ws.cell(4, 13, "{{hk1_header}}").fill = green
    ws.cell(4, 14, "{{hk2_header}}").fill = peach
    ws.cell(4, 15, "{{year_header}}").fill = none_fill

    ws.cell(5, 3, "Số ĐVHT")

    # Distinct column widths matching real template pattern
    ws.column_dimensions["G"].width = 4.0
    ws.column_dimensions["H"].width = 6.5
    ws.column_dimensions["I"].width = 4.0
    ws.column_dimensions["J"].width = 7.0
    ws.column_dimensions["K"].width = 4.0
    ws.column_dimensions["L"].width = 7.5
    ws.column_dimensions["M"].width = 8.0
    ws.column_dimensions["N"].width = 8.5
    ws.column_dimensions["O"].width = 9.0

    wb.save(path)
    return path


def test_export_preserves_distinct_hk1_hk2_summary_fills_and_widths(tmp_path: Path) -> None:
    """Expanding HK1 to 3 courses must not overwrite HK2/summary colors or lose column widths."""
    template = _make_colored_template(tmp_path / "template.xlsx")
    class_cfg = ClassConfig(
        class_key="XNTHK3",
        display_title="Bảng điểm",
        cohort_label="Khóa 2026",
        hk1_header="TBC HK1",
        hk2_header="TBC HK2",
        year_header="Cả năm",
        hk1=["H1", "H2", "H3"],
        hk2=["K1", "K2", "PF1"],
    )
    all_codes = ["H1", "H2", "H3", "K1", "K2", "PF1"]
    report = ClassReport(
        class_config=class_cfg,
        course_labels={c: c for c in all_codes},
        course_credits={c: (None if c == "PF1" else Decimal("2")) for c in all_codes},
        hk1_credits=Decimal("6"),
        hk2_credits=Decimal("4"),
        year_credits=Decimal("10"),
        students=[
            CalculatedStudentRow(
                student_id="SV001",
                full_name="An",
                group_no="01",
                class_label="XNTHK3",
                dob="2008-01-01",
                course_cells={c: CalculatedCourseCell(c, "", Decimal("8.0") if c != "PF1" else "Đ") for c in all_codes},
                hk1_gpa=Decimal("8.0"),
                hk2_gpa=Decimal("8.0"),
                year_gpa=Decimal("8.0"),
            )
        ],
        anomalies=[],
        course_types={c: ("pass_fail" if c == "PF1" else "numeric") for c in all_codes},
    )
    out_cfg = OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, [])
    out_path = export_class_report(report, template, tmp_path / "out", out_cfg, date_str="20261223")

    wb = load_workbook(out_path)
    ws = wb["XNTHK3"]

    # HK1: cols G:H (7,8), I:J (9,10), K:L (11,12) -> GREEN FFC2D69B
    for col in (7, 9, 11):
        assert ws.cell(4, col).fill.fgColor.rgb == "FFC2D69B"
        assert ws.column_dimensions[get_column_letter(col)].width == 4.0
        assert ws.column_dimensions[get_column_letter(col + 1)].width == 6.5

    # HK2: cols M:N (13,14), O:P (15,16) -> PEACH FFFBD4B4
    for col in (13, 15):
        assert ws.cell(4, col).fill.fgColor.rgb == "FFFBD4B4"
        assert ws.column_dimensions[get_column_letter(col)].width == 4.0
        assert ws.column_dimensions[get_column_letter(col + 1)].width == 7.0

    # no_gpa: cols Q:R (17,18) -> PEACH FFFBD4B4
    assert ws.cell(4, 17).fill.fgColor.rgb == "FFFBD4B4"
    assert ws.column_dimensions[get_column_letter(17)].width == 4.0
    assert ws.column_dimensions[get_column_letter(18)].width == 7.5

    # Summaries: S (19)=hk1 green, T (20)=hk2 peach, U (21)=year no fill
    assert ws.cell(4, 19).fill.fgColor.rgb == "FFC2D69B"
    assert ws.cell(4, 20).fill.fgColor.rgb == "FFFBD4B4"
    assert ws.cell(4, 21).fill.fill_type is None
    assert ws.column_dimensions["S"].width == 8.0
    assert ws.column_dimensions["T"].width == 8.5
    assert ws.column_dimensions["U"].width == 9.0


def test_handle_all_skips_interactive_override_prompt(tmp_path: Path) -> None:
    """handle_all calls handle_check with prompt_override=False."""
    rules_path = tmp_path / "config" / "rules.toml"
    rules_path.parent.mkdir(parents=True, exist_ok=True)
    rules_path.write_text("[paths]\ninput_dir = 'input'\n", encoding="utf-8")
    with (
        patch("gradeflow.cli.handle_import", return_value=0),
        patch("gradeflow.cli.handle_extract_example", return_value=0),
        patch("gradeflow.cli.handle_check", return_value=0) as mock_check,
        patch("gradeflow.cli.handle_export", return_value=tmp_path / "out.xlsx"),
    ):
        assert handle_all(class_key="XNTHK3", root_dir=tmp_path) == 0

    assert mock_check.call_args.kwargs.get("prompt_override") is False
