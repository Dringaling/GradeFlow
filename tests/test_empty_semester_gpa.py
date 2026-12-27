"""Failed-first tests for Bug #2: empty semester excluded from year GPA across all policies."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from gradeflow.calculator import calculate_class_report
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


def _setup_two_semester_db(
    db_path: Path,
    *,
    grade_hk1_m1: bool = True,
    grade_hk2_m3: bool = False,
    grade_hk2_pf: bool = False,
):
    conn = connect_database(db_path)
    initialize_schema(conn)
    upsert_course(conn, "M1", "Môn 1", "Môn 1", 3.0, "numeric", True)
    upsert_course(conn, "M2", "Môn 2", "Môn 2", 2.0, "numeric", True)
    upsert_course(conn, "M3", "Môn 3", "Môn 3", 3.0, "numeric", True)
    upsert_course(conn, "M4", "Môn 4", "Môn 4", 2.0, "numeric", True)
    upsert_course(conn, "PF2", "Môn ĐK HK2", "Môn ĐK HK2", None, "pass_fail", False)
    upsert_student(conn, "SV01", "Nguyễn Văn A", group_no="01", source_priority=30)

    if grade_hk1_m1:
        b1 = insert_import_batch(
            conn,
            class_key="LOP1",
            file_role="score_sheet",
            file_name="m1.xlsx",
            file_sha256="h_m1",
            object_code="M1.2627.LOP1",
            course_code="M1",
            academic_year="2627",
            class_code="LOP1",
            extra_tags=None,
            exam_date="2026-10-01",
            attempt_no=1,
        )
        insert_exam_record(
            conn,
            batch_id=b1,
            class_key="LOP1",
            student_id="SV01",
            course_code="M1",
            attempt_no=1,
            exam_date="2026-10-01",
            score_hp=8.0,
            status="passed",
        )

    if grade_hk2_m3:
        b3 = insert_import_batch(
            conn,
            class_key="LOP1",
            file_role="score_sheet",
            file_name="m3.xlsx",
            file_sha256="h_m3",
            object_code="M3.2627.LOP1",
            course_code="M3",
            academic_year="2627",
            class_code="LOP1",
            extra_tags=None,
            exam_date="2027-02-01",
            attempt_no=1,
        )
        insert_exam_record(
            conn,
            batch_id=b3,
            class_key="LOP1",
            student_id="SV01",
            course_code="M3",
            attempt_no=1,
            exam_date="2027-02-01",
            score_hp=6.0,
            status="passed",
        )

    if grade_hk2_pf:
        bpf = insert_import_batch(
            conn,
            class_key="LOP1",
            file_role="score_sheet",
            file_name="pf2.xlsx",
            file_sha256="h_pf2",
            object_code="PF2.2627.LOP1",
            course_code="PF2",
            academic_year="2627",
            class_code="LOP1",
            extra_tags=None,
            exam_date="2027-02-05",
            attempt_no=1,
        )
        insert_exam_record(
            conn,
            batch_id=bpf,
            class_key="LOP1",
            student_id="SV01",
            course_code="PF2",
            attempt_no=1,
            exam_date="2027-02-05",
            score_hp=None,
            status="pass_dk",
        )
    return conn


def _make_catalog() -> dict[str, CourseEntry]:
    return {
        "M1": CourseEntry("M1", "Môn 1", "Môn 1", credits=3.0, score_type="numeric", is_gpa_counted=True),
        "M2": CourseEntry("M2", "Môn 2", "Môn 2", credits=2.0, score_type="numeric", is_gpa_counted=True),
        "M3": CourseEntry("M3", "Môn 3", "Môn 3", credits=3.0, score_type="numeric", is_gpa_counted=True),
        "M4": CourseEntry("M4", "Môn 4", "Môn 4", credits=2.0, score_type="numeric", is_gpa_counted=True),
        "PF2": CourseEntry("PF2", "Môn ĐK HK2", "Môn ĐK HK2", credits=None, score_type="pass_fail", is_gpa_counted=False),
    }


def test_empty_hk2_excluded_from_year_gpa_under_all_policies(tmp_path: Path) -> None:
    """When HK2 has 0 graded courses, hk2_gpa is None and year_gpa == hk1_gpa under ALL policies."""
    conn = _setup_two_semester_db(tmp_path / "grades.db", grade_hk1_m1=True, grade_hk2_m3=False)
    hist = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
    cls_cfg = ClassConfig(class_key="LOP1", hk1=["M1", "M2"], hk2=["M3", "M4"], no_gpa=[])
    try:
        for policy, expected_hk1 in (
            ("treat_as_zero", Decimal("4.8")),  # (8.0*3 + 0*2) / (3+2) = 4.8; HK2 (5cr) NOT included!
            ("exclude_from_denom", Decimal("8.0")),
            ("exclude_class_ungraded", Decimal("8.0")),
        ):
            report = calculate_class_report(
                conn,
                cls_cfg,
                _make_catalog(),
                history_cfg=hist,
                gpa_cfg=GpaConfig(4.0, 1, policy, "zero_in_gpa"),
            )
            stu = report.students[0]
            assert stu.hk1_gpa == expected_hk1, f"policy={policy}"
            assert stu.hk2_gpa is None, f"policy={policy}: empty HK2 must be None, not 0.0"
            assert stu.year_gpa == expected_hk1, f"policy={policy}: year_gpa must equal hk1_gpa"
    finally:
        conn.close()


def test_empty_hk1_excluded_from_year_gpa_when_only_hk2_graded(tmp_path: Path) -> None:
    """Symmetrically, when HK1 has 0 graded courses and HK2 has grades, hk1_gpa is None and year_gpa == hk2_gpa."""
    conn = _setup_two_semester_db(tmp_path / "grades.db", grade_hk1_m1=False, grade_hk2_m3=True)
    hist = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
    cls_cfg = ClassConfig(class_key="LOP1", hk1=["M1", "M2"], hk2=["M3", "M4"], no_gpa=[])
    try:
        report = calculate_class_report(
            conn,
            cls_cfg,
            _make_catalog(),
            history_cfg=hist,
            gpa_cfg=GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa"),
        )
        stu = report.students[0]
        assert stu.hk1_gpa is None
        assert stu.hk2_gpa == Decimal("3.6")  # (6.0*3 + 0*2)/5
        assert stu.year_gpa == Decimal("3.6")
    finally:
        conn.close()


def test_hk2_with_only_pass_fail_graded_still_treated_as_empty_for_gpa(tmp_path: Path) -> None:
    """A pass_fail course graded in HK2 does not activate HK2 GPA denominator."""
    conn = _setup_two_semester_db(
        tmp_path / "grades.db", grade_hk1_m1=True, grade_hk2_m3=False, grade_hk2_pf=True
    )
    hist = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
    cls_cfg = ClassConfig(class_key="LOP1", hk1=["M1", "M2"], hk2=["M3", "M4", "PF2"], no_gpa=[])
    try:
        report = calculate_class_report(
            conn,
            cls_cfg,
            _make_catalog(),
            history_cfg=hist,
            gpa_cfg=GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa"),
        )
        stu = report.students[0]
        assert stu.hk1_gpa == Decimal("4.8")
        assert stu.hk2_gpa is None
        assert stu.year_gpa == Decimal("4.8")
    finally:
        conn.close()


def test_formula_mode_empty_hk2_keeps_row5_credits_and_matches_values(tmp_path: Path) -> None:
    """In formula mode when HK2 has 0 graded courses, Row 5 keeps full credits, HK2 cell is blank, and Year divides by HK1 only."""
    conn = _setup_two_semester_db(tmp_path / "grades.db", grade_hk1_m1=True, grade_hk2_m3=False)
    hist = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
    cls_cfg = ClassConfig(class_key="LOP1", hk1=["M1", "M2"], hk2=["M3", "M4"], no_gpa=[])
    out_cfg = OutputConfig(
        value_mode="formula",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=False,
        sort_students_by=["group_no", "full_name", "student_id"],
    )
    template = REPO_ROOT / "templates" / "output_template.xlsx"
    try:
        report = calculate_class_report(
            conn,
            cls_cfg,
            _make_catalog(),
            history_cfg=hist,
            gpa_cfg=GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa"),
        )
        out_path = export_class_report(
            report, template, tmp_path / "out", out_cfg, mode_override="formula", date_str="20261227"
        )
    finally:
        conn.close()

    wb = load_workbook(out_path, data_only=False)
    try:
        ws = wb.active
        # HK1: M1(G,H), M2(I,J) -> 4 cols; HK2: M3(K,L), M4(M,N) -> 4 cols; empty no_gpa omitted on 17-col template
        # Summary cols: HK1=O(15), HK2=P(16), Year=Q(17)
        assert ws.cell(5, 15).value == "=SUM(G5:J5)"
        assert ws.cell(5, 16).value == "=SUM(K5:N5)"
        assert ws.cell(5, 17).value == "=O5+P5"

        hk1_formula = ws.cell(6, 15).value
        hk2_formula = ws.cell(6, 16).value
        year_formula = ws.cell(6, 17).value

        assert hk1_formula == '=IFERROR(SUMPRODUCT(G6:J6,G5:J5)/O5,"")'
        assert hk2_formula in ("", None)
        assert year_formula == '=IFERROR(SUMPRODUCT(G6:J6,G5:J5)/O5,"")'
    finally:
        wb.close()


def test_non_empty_hk2_still_applies_treat_as_zero(tmp_path: Path) -> None:
    """Once HK2 has at least 1 graded GPA course, treat_as_zero includes full HK1+HK2 credits."""
    conn = _setup_two_semester_db(tmp_path / "grades.db", grade_hk1_m1=True, grade_hk2_m3=True)
    hist = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
    cls_cfg = ClassConfig(class_key="LOP1", hk1=["M1", "M2"], hk2=["M3", "M4"], no_gpa=[])
    try:
        report = calculate_class_report(
            conn,
            cls_cfg,
            _make_catalog(),
            history_cfg=hist,
            gpa_cfg=GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa"),
        )
        stu = report.students[0]
        assert stu.hk1_gpa == Decimal("4.8")  # (8*3 + 0*2) / 5
        assert stu.hk2_gpa == Decimal("3.6")  # (6*3 + 0*2) / 5
        assert stu.year_gpa == Decimal("4.2")  # (24 + 18) / 10
    finally:
        conn.close()
