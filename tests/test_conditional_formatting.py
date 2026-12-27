"""Failed-first tests for Module 010: dynamic yellow/red-bold Conditional Formatting for failing grades (< threshold and 'KĐ')."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from gradeflow.calculator import (
    CalculatedCourseCell,
    CalculatedStudentRow,
    ClassReport,
    calculate_class_report,
)
from gradeflow.config import ClassConfig, CourseEntry, GpaConfig, HistoryColumnConfig, OutputConfig
from gradeflow.db import (
    connect_database,
    initialize_schema,
    insert_exam_record,
    insert_import_batch,
    upsert_course,
    upsert_student,
)
from gradeflow.exporter import export_class_report

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_output_template_has_no_stale_conditional_formatting() -> None:
    """templates/output_template.xlsx must not ship stale hardcoded CF rules like H6 J6 L6."""
    wb = load_workbook(REPO_ROOT / "templates" / "output_template.xlsx")
    try:
        assert len(wb.active.conditional_formatting) == 0
    finally:
        wb.close()


def _make_mixed_report(
    *,
    student_count: int = 3,
    pass_threshold: Decimal = Decimal("4.0"),
) -> ClassReport:
    # HK1: N1 (numeric, cols 7-8 -> H), PF_HK1 (pass_fail in hk1, cols 9-10 -> J)
    # HK2: N2 (numeric, cols 11-12 -> L)
    # no_gpa: PF_NG (pass_fail, cols 13-14 -> N)
    # Summary: HK1=O(15), HK2=P(16), Year=Q(17)
    all_codes = ["N1", "PF_HK1", "N2", "PF_NG"]
    students = [
        CalculatedStudentRow(
            student_id=f"SV0{idx}",
            full_name=f"Sinh Viên {idx}",
            group_no="01",
            class_label="TEST1",
            dob="2008-01-01",
            course_cells={
                "N1": CalculatedCourseCell("N1", "3.5; 4.0" if idx == 1 else "", Decimal("3.9") if idx == 1 else Decimal("4.0")),
                "PF_HK1": CalculatedCourseCell("PF_HK1", "", "KĐ" if idx == 1 else "Đ"),
                "N2": CalculatedCourseCell("N2", "", Decimal("0.0") if idx == 2 else Decimal("7.5")),
                "PF_NG": CalculatedCourseCell("PF_NG", "KĐ; Đ" if idx == 2 else "", "KĐ" if idx == 3 else "Đ"),
            },
            hk1_gpa=Decimal("3.9") if idx == 1 else Decimal("4.0"),
            hk2_gpa=Decimal("0.0") if idx == 2 else Decimal("7.5"),
            year_gpa=Decimal("3.5") if idx == 1 else Decimal("5.8"),
        )
        for idx in range(1, student_count + 1)
    ]
    return ClassReport(
        class_config=ClassConfig(class_key="TEST1", hk1=["N1", "PF_HK1"], hk2=["N2"], no_gpa=["PF_NG"]),
        course_labels={"N1": "Toán", "PF_HK1": "Điều kiện", "N2": "Lý", "PF_NG": "GDTC"},
        course_credits={"N1": Decimal("3"), "PF_HK1": None, "N2": Decimal("2"), "PF_NG": None},
        hk1_credits=Decimal("3"),
        hk2_credits=Decimal("2"),
        year_credits=Decimal("5"),
        students=students,
        graded_courses=set(all_codes),
        course_types={"N1": "numeric", "PF_HK1": "pass_fail", "N2": "numeric", "PF_NG": "pass_fail"},
        pass_threshold=pass_threshold,
    )


def _extract_cf_map(ws) -> dict[str, list]:
    return {str(cf.sqref): list(cf.rules) for cf in ws.conditional_formatting}


def test_numeric_and_pass_fail_right_columns_get_yellow_red_bold_cf_rules(tmp_path: Path) -> None:
    """Right-hand score columns get yellow fill + bold red font CF; left history and summary cols get none."""
    template = REPO_ROOT / "templates" / "output_template.xlsx"
    out_cfg = OutputConfig(
        value_mode="values",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=False,
        sort_students_by=["group_no", "full_name", "student_id"],
    )
    report = _make_mixed_report(student_count=3, pass_threshold=Decimal("4.0"))

    for mode in ("values", "formula"):
        out_path = export_class_report(
            report, template, tmp_path / mode, out_cfg, mode_override=mode, date_str="20261228"
        )
        wb = load_workbook(out_path, data_only=False)
        try:
            ws = wb.active
            cf_map = _extract_cf_map(ws)
            assert "H6 J6 L6" not in cf_map

            # Expected exact set of CF sqrefs on 17-col template:
            # G:H=N1 (hk1_gpa), I:J=N2 (hk2_gpa), K:L=PF_HK1 (hk1_no_gpa), M:N=PF_NG (hk2_no_gpa).
            assert set(cf_map.keys()) == {"H6:H8", "J6:J8", "L6:L8", "N6:N8"}

            for col_letter in ("H", "J"):
                rules = cf_map[f"{col_letter}6:{col_letter}8"]
                assert len(rules) == 1
                rule = rules[0]
                assert rule.type == "expression"
                assert rule.formula == [f"AND(ISNUMBER({col_letter}6),{col_letter}6<4)"]
                assert rule.dxf is not None
                assert rule.dxf.font.bold is True
                assert rule.dxf.font.color.rgb == "FFFF0000"
                assert rule.dxf.fill.fgColor.rgb == "FFFFFF00"
                assert rule.dxf.fill.bgColor.rgb == "FFFFFF00"

            for col_letter in ("L", "N"):
                rules = cf_map[f"{col_letter}6:{col_letter}8"]
                assert len(rules) == 1
                rule = rules[0]
                assert rule.type == "expression"
                assert rule.formula == [f'{col_letter}6="KĐ"']
                assert rule.dxf is not None
                assert rule.dxf.font.bold is True
                assert rule.dxf.font.color.rgb == "FFFF0000"
                assert rule.dxf.fill.fgColor.rgb == "FFFFFF00"
                assert rule.dxf.fill.bgColor.rgb == "FFFFFF00"
        finally:
            wb.close()


def test_cf_uses_custom_global_pass_threshold_from_gpa_config(tmp_path: Path) -> None:
    """calculate_class_report propagates gpa_cfg.pass_threshold (e.g. 4.5) into exported CF formulas."""
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        upsert_course(conn, "M1", "Môn 1", "Môn 1", 3.0, "numeric", True)
        upsert_student(conn, "SV01", "Nguyễn Văn A", group_no="01", source_priority=30)
        b1 = insert_import_batch(
            conn,
            class_key="TEST1",
            file_role="score_sheet",
            file_name="m1.xlsx",
            file_sha256="h1",
            course_code="M1",
            attempt_no=1,
        )
        insert_exam_record(
            conn,
            batch_id=b1,
            class_key="TEST1",
            student_id="SV01",
            course_code="M1",
            attempt_no=1,
            exam_date="2026-10-01",
            score_hp=4.4,
            status="failed",
        )
        report = calculate_class_report(
            conn,
            ClassConfig(class_key="TEST1", hk1=["M1"], hk2=[], no_gpa=[]),
            {"M1": CourseEntry("M1", "Môn 1", "Môn 1", credits=3.0)},
            history_cfg=HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"]),
            gpa_cfg=GpaConfig(pass_threshold=4.5, round_gpa_decimals=1, ungraded_policy="treat_as_zero", special_k_policy="zero_in_gpa"),
        )
    finally:
        conn.close()

    assert report.pass_threshold == Decimal("4.5")
    out_path = export_class_report(
        report,
        REPO_ROOT / "templates" / "output_template.xlsx",
        tmp_path / "out",
        OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, []),
        date_str="20261228",
    )
    wb = load_workbook(out_path)
    try:
        cf_map = _extract_cf_map(wb.active)
        assert list(cf_map.keys()) == ["H6"]
        assert cf_map["H6"][0].formula == ["AND(ISNUMBER(H6),H6<4.5)"]
    finally:
        wb.close()


def test_cf_skipped_cleanly_when_zero_students(tmp_path: Path) -> None:
    """With 0 students, no inverted CF ranges (e.g. H6:H5) or stale template rules exist."""
    report = _make_mixed_report(student_count=0)
    out_path = export_class_report(
        report,
        REPO_ROOT / "templates" / "output_template.xlsx",
        tmp_path / "out",
        OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, []),
        date_str="20261228",
    )
    wb = load_workbook(out_path)
    try:
        assert len(wb.active.conditional_formatting) == 0
    finally:
        wb.close()
