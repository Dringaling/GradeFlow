"""Regression tests for TỔ/LỚP/KHÓA extraction and grouped XML template column widths."""

from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from gradeflow.calculator import CalculatedCourseCell, CalculatedStudentRow, ClassReport
from gradeflow.config import ClassConfig, OutputConfig
from gradeflow.db import connect_database, initialize_schema, list_students
from gradeflow.exporter import export_class_report
from gradeflow.importer import apply_import_plan, detect_conflicts, resolve_conflicts
from gradeflow.parsers.score_sheet import parse_score_sheet


def test_score_sheet_and_importer_populate_group_class_and_cohort(tmp_path: Path) -> None:
    """KHÓA, LỚP, and TỔ columns in score sheets flow through importer into students table."""
    sheet_path = tmp_path / "GENB03.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["KẾT QUẢ THI HỌC PHẦN: SINH HỌC VÀ DI TRUYỀN"])
    ws.append(["ĐỐI TƯỢNG: GENB03.2627.XNTHK3.TH.T81T82   LẦN THI: 1"])
    ws.append(["NGÀY THI: 24/10/2026 - NĂM HỌC: 2026 - 2027"])
    ws.append(["STT", "MÃ SV", "HỌ VÀ TÊN", "KHÓA", "LỚP", "TỔ", "ĐIỂM HP"])
    ws.append(["1", "SV001", "NGUYỄN VĂN AN", "2026", "XNTH", "81", "7.5"])
    wb.save(sheet_path)

    parsed = parse_score_sheet(sheet_path)
    assert parsed.records[0].cohort == "2026"
    assert parsed.records[0].class_label == "XNTH"
    assert parsed.records[0].group_no == "81"

    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        plan = detect_conflicts(conn, "XNTHK3", [parsed])
        resolved = resolve_conflicts(plan, lambda _: {})
        assert resolved is not None
        apply_import_plan(conn, resolved)
        students = list_students(conn)
        assert len(students) == 1
        assert students[0]["cohort"] == "2026"
        assert students[0]["class_label"] == "XNTH"
        assert students[0]["group_no"] == "81"
    finally:
        conn.close()


def test_export_expands_grouped_template_column_widths(tmp_path: Path) -> None:
    """Grouped <col min='7' max='12' width='3.91'> applies 3.91 to BOTH left and right course cols."""
    template_path = tmp_path / "template.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.cell(1, 7, "{{display_title}}")
    ws.merge_cells("G1:O1")
    ws.cell(2, 7, "{{cohort_label}}")
    ws.merge_cells("G2:O2")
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

    # Simulate Excel/LibreOffice grouped <col min="7" max="12" width="3.91"/>
    dim_courses = ws.column_dimensions["G"]
    dim_courses.min = 7
    dim_courses.max = 12
    dim_courses.width = 3.91

    dim_sums = ws.column_dimensions["M"]
    dim_sums.min = 13
    dim_sums.max = 15
    dim_sums.width = 6.77

    wb.save(template_path)

    report = ClassReport(
        class_config=ClassConfig(
            class_key="XNTHK3",
            hk1=["H1", "H2"],
            hk2=["K1"],
            no_gpa=[],
        ),
        course_labels={"H1": "H1", "H2": "H2", "K1": "K1"},
        course_credits={"H1": Decimal("2"), "H2": Decimal("3"), "K1": Decimal("2")},
        hk1_credits=Decimal("5"),
        hk2_credits=Decimal("2"),
        year_credits=Decimal("7"),
        students=[
            CalculatedStudentRow(
                student_id="SV001",
                full_name="An",
                group_no="81",
                class_label="XNTH",
                dob=None,
                course_cells={
                    "H1": CalculatedCourseCell("H1", "", Decimal("8.0")),
                    "H2": CalculatedCourseCell("H2", "", Decimal("7.0")),
                    "K1": CalculatedCourseCell("K1", "", Decimal("9.0")),
                },
                hk1_gpa=Decimal("7.4"),
                hk2_gpa=Decimal("9.0"),
                year_gpa=Decimal("7.9"),
            )
        ],
        anomalies=[],
    )
    out_cfg = OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, [])
    out_path = export_class_report(report, template_path, tmp_path / "out", out_cfg, date_str="20261223")

    out_wb = load_workbook(out_path)
    out_ws = out_wb["XNTHK3"]
    # Both left and right columns of every course pair must equal 3.91
    for col in range(7, 15):
        assert out_ws.column_dimensions[get_column_letter(col)].width == 3.91
    # All 3 summary columns (cols 15, 16, 17) must equal 6.77
    for col in (15, 16, 17):
        assert out_ws.column_dimensions[get_column_letter(col)].width == 6.77
