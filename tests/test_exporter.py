"""Failed-first tests for Excel workbook export (values and formula modes)."""

from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook
import pytest

from gradeflow.calculator import (
    CalculatedCourseCell,
    CalculatedStudentRow,
    ClassReport,
)
from gradeflow.config import ClassConfig, OutputConfig
from gradeflow.errors import ExportError
from gradeflow.exporter import export_class_report, resolve_output_filename


def _make_template(path: Path) -> Path:
    """Create a synthetic output_template.xlsx matching the real template's layout."""
    wb = Workbook()
    ws = wb.active
    ws.title = "TEMPLATE"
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
    ws.cell(4, 7, "{{hk1_course}}")
    ws.merge_cells("G4:H4")
    ws.cell(4, 9, "{{hk2_course}}")
    ws.merge_cells("I4:J4")
    ws.cell(4, 11, "{{no_gpa_course}}")
    ws.merge_cells("K4:L4")
    ws.cell(4, 13, "{{hk1_header}}")
    ws.cell(4, 14, "{{hk2_header}}")
    ws.cell(4, 15, "{{year_header}}")
    ws.cell(5, 3, "Số ĐVHT")
    wb.save(path)
    return path


def _sample_report(missing_credit: bool = False) -> ClassReport:
    class_cfg = ClassConfig(
        class_key="XNTHK3",
        display_title="Bảng điểm năm 1",
        cohort_label="Khóa 2026 - 2030",
        hk1_header="TBC HK1",
        hk2_header="TBC HK2",
        year_header="Cả năm",
        hk1=["C1"],
        hk2=["C2", "PF1"],
    )
    return ClassReport(
        class_config=class_cfg,
        course_labels={"C1": "Môn 1", "C2": "Môn 2", "PF1": "GDTC"},
        course_credits={"C1": None if missing_credit else Decimal("3"), "C2": Decimal("2"), "PF1": None},
        hk1_credits=Decimal("3"),
        hk2_credits=Decimal("2"),
        year_credits=Decimal("5"),
        students=[
            CalculatedStudentRow(
                student_id="SV001",
                full_name="Nguyễn Văn An",
                group_no="01",
                class_label="XNTHK3",
                dob="2008-05-12",
                course_cells={
                    "C1": CalculatedCourseCell("C1", "", Decimal("8.0")),
                    "C2": CalculatedCourseCell("C2", "5.0; 7.0", Decimal("7.0")),
                    "PF1": CalculatedCourseCell("PF1", "", "Đ"),
                },
                hk1_gpa=Decimal("8.0"),
                hk2_gpa=Decimal("7.0"),
                year_gpa=Decimal("7.6"),
            )
        ],
        anomalies=[],
        course_types={"C1": "numeric", "C2": "numeric", "PF1": "pass_fail"},
    )


def test_resolve_output_filename_increments_counter(tmp_path: Path) -> None:
    """When XNTHK3_20261223_01.xlsx already exists, next export gets _02."""
    (tmp_path / "XNTHK3_20261223_01.xlsx").write_bytes(b"old")
    output_cfg = OutputConfig(
        value_mode="values",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=True,
        sort_students_by=["group_no", "full_name", "student_id"],
    )
    chosen = resolve_output_filename(tmp_path, output_cfg, "XNTHK3", date_str="20261223")
    assert chosen.name == "XNTHK3_20261223_02.xlsx"


def test_export_values_mode_writes_numbers_and_audit_sheet(tmp_path: Path) -> None:
    """Values mode writes literal totals, GPA numbers, and Kiem_tra audit sheet."""
    template = _make_template(tmp_path / "template.xlsx")
    output_dir = tmp_path / "out"
    output_cfg = OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", True, [])
    out_path = export_class_report(_sample_report(), template, output_dir, output_cfg, date_str="20261223")
    wb = load_workbook(out_path)
    assert "XNTHK3" in wb.sheetnames
    assert "Kiem_tra" in wb.sheetnames
    ws = wb["XNTHK3"]
    # Credits must sit in the RIGHT column of each course pair (col H=8, col J=10).
    assert ws.cell(5, 7).value is None
    assert ws.cell(5, 8).value == 3
    assert ws.cell(5, 9).value is None
    assert ws.cell(5, 10).value == 2
    assert ws.cell(5, 13).value == 3
    assert ws.cell(5, 14).value == 2
    assert ws.cell(5, 15).value == 5
    assert ws.cell(6, 15).value == 7.6


def test_export_formula_mode_writes_sum_and_sumproduct_and_right_credits(tmp_path: Path) -> None:
    """Formula mode writes =SUM(...) totals and =IFERROR(SUMPRODUCT(...)/..., '') GPA formulas."""
    template = _make_template(tmp_path / "template.xlsx")
    output_dir = tmp_path / "out"
    output_cfg = OutputConfig("formula", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, [])
    out_path = export_class_report(_sample_report(), template, output_dir, output_cfg, date_str="20261223")
    wb = load_workbook(out_path)
    ws = wb["XNTHK3"]
    assert ws.cell(5, 8).value == 3
    assert ws.cell(5, 10).value == 2
    assert str(ws.cell(5, 13).value).startswith("=SUM(")
    assert str(ws.cell(5, 14).value).startswith("=SUM(")
    assert str(ws.cell(5, 15).value).startswith("=")
    assert "SUMPRODUCT" in str(ws.cell(6, 13).value)
    assert "SUMPRODUCT" in str(ws.cell(6, 14).value)
    assert "SUMPRODUCT" in str(ws.cell(6, 15).value)
    assert "G1:O1" in [str(r) for r in ws.merged_cells.ranges]


def test_export_rejects_missing_credits_for_gpa_course(tmp_path: Path) -> None:
    """Export fails cleanly with Vietnamese ExportError when a GPA course lacks ĐVHT."""
    template = _make_template(tmp_path / "template.xlsx")
    output_cfg = OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, [])
    with pytest.raises(ExportError) as exc_info:
        export_class_report(_sample_report(missing_credit=True), template, tmp_path / "out", output_cfg)
    assert "C1" in str(exc_info.value)
