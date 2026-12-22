"""Regression test ensuring empty curriculum groups keep blank template column pairs."""

from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from gradeflow.calculator import (
    CalculatedCourseCell,
    CalculatedStudentRow,
    ClassReport,
)
from gradeflow.config import ClassConfig, OutputConfig
from gradeflow.exporter import export_class_report
from tests.test_exporter import _make_template


def test_export_keeps_blank_columns_for_empty_hk2_and_no_gpa(tmp_path: Path) -> None:
    """When hk2 and no_gpa are empty, summary headers stay at M/N/O instead of shifting left."""
    template = _make_template(tmp_path / "template.xlsx")
    class_cfg = ClassConfig(
        class_key="XNTHK3",
        display_title="Bảng điểm năm 1",
        cohort_label="Khóa 2026 - 2030",
        hk1_header="TBC HK1",
        hk2_header="TBC HK2",
        year_header="Cả năm",
        hk1=["GENB03"],
        hk2=[],
        no_gpa=[],
    )
    report = ClassReport(
        class_config=class_cfg,
        course_labels={"GENB03": "Sinh học & Di truyền"},
        course_credits={"GENB03": Decimal("3")},
        hk1_credits=Decimal("3"),
        hk2_credits=Decimal("0"),
        year_credits=Decimal("3"),
        students=[
            CalculatedStudentRow(
                student_id="SV001",
                full_name="Nguyễn Văn An",
                group_no="01",
                class_label="XNTHK3",
                dob="2008-05-12",
                course_cells={
                    "GENB03": CalculatedCourseCell("GENB03", "", Decimal("8.0")),
                },
                hk1_gpa=Decimal("8.0"),
                hk2_gpa=None,
                year_gpa=Decimal("8.0"),
            )
        ],
        anomalies=[],
    )
    output_cfg = OutputConfig(
        value_mode="formula",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=False,
        sort_students_by=[],
    )
    out_path = export_class_report(report, template, tmp_path / "out", output_cfg, date_str="20261223")
    wb = load_workbook(out_path)
    ws = wb["XNTHK3"]

    # G:H = GENB03
    assert ws.cell(4, 7).value == "Sinh học & Di truyền"
    assert ws.cell(5, 8).value == 3
    # I:J = blank HK2 placeholder pair (merged, no header text shifted in)
    assert ws.cell(4, 9).value is None
    assert ws.cell(5, 10).value is None
    # K:L = blank no_gpa placeholder pair (merged, no header text shifted in)
    assert ws.cell(4, 11).value is None
    assert ws.cell(5, 12).value is None
    # M, N, O = summary headers preserved at original template positions
    assert ws.cell(4, 13).value == "TBC HK1"
    assert ws.cell(4, 14).value == "TBC HK2"
    assert ws.cell(4, 15).value == "Cả năm"
    # Merged ranges include the blank pairs and full title banner G1:O1
    merged = {str(r) for r in ws.merged_cells.ranges}
    assert "G4:H4" in merged
    assert "I4:J4" in merged
    assert "K4:L4" in merged
    assert "G1:O1" in merged
    assert "G2:O2" in merged
    # Formula mode: HK2 total credits is 0 and HK2 GPA does not crash or divide by zero
    assert ws.cell(5, 13).value == "=SUM(G5:H5)"
    assert ws.cell(5, 14).value == 0
    assert ws.cell(6, 14).value in (None, "")
