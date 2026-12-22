"""Failed-first tests for grade calculation, history column, sorting, and overrides."""

from decimal import Decimal
from pathlib import Path

from gradeflow.config import ClassConfig, CourseEntry, GpaConfig, HistoryColumnConfig
from gradeflow.db import (
    connect_database,
    initialize_schema,
    insert_exam_record,
    insert_import_batch,
    upsert_course,
    upsert_manual_override,
    upsert_student,
)
from gradeflow.calculator import (
    calculate_class_report,
    round_half_up,
)


def test_round_half_up_avoids_bankers_rounding() -> None:
    """7.25 rounds up to 7.3 under ROUND_HALF_UP (not 7.2)."""
    assert round_half_up(Decimal("7.25"), 1) == Decimal("7.3")
    assert round_half_up(Decimal("7.24"), 1) == Decimal("7.2")


def test_history_column_final_scores_gpa_and_sorting(tmp_path: Path) -> None:
    """Verify history formatting, special K, pass_fail, treat_as_zero GPA, overrides, and sorting."""
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        batch_id = insert_import_batch(
            conn,
            class_key="XNTHK3",
            file_role="score_sheet",
            file_name="s.xlsx",
            file_sha256="h1",
            object_code="GENB03.2627.XNTHK3",
            course_code="GENB03",
            academic_year="2627",
            class_code="XNTHK3",
            extra_tags=None,
            exam_date="2026-10-24",
            attempt_no=1,
        )
        upsert_course(conn, "C1", "Môn 1", "Môn 1", 3.0, "numeric", True)
        upsert_course(conn, "C2", "Môn 2", "Môn 2", 2.0, "numeric", True)
        upsert_course(conn, "PF1", "GDTC", "GDTC", None, "pass_fail", False)

        # Sorting: group_no -> full_name -> student_id
        upsert_student(conn, "SV02", "Trần Bình", group_no="02", source_priority=30)
        upsert_student(conn, "SV01", "Nguyễn An", group_no="01", source_priority=30)
        upsert_student(conn, "SV03", "An Nguyễn", group_no="01", source_priority=30)

        # SV01: C1 single normal numeric attempt (7.5 -> left blank, right 7.5)
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV01", course_code="C1", attempt_no=1, exam_date="2026-10-01", score_hp=7.5, status="passed")
        # SV01: C2 ungraded (treat_as_zero -> GPA = (7.5*3 + 0*2)/5 = 4.5)
        # SV01: PF1 2 attempts (KĐ; Đ -> left "KĐ; Đ", right "Đ")
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV01", course_code="PF1", attempt_no=1, exam_date="2026-10-01", score_hp=None, status="fail_dk")
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV01", course_code="PF1", attempt_no=2, exam_date="2026-10-20", score_hp=None, status="pass_dk")

        # SV02: C1 3 attempts (3.6, 4.8, 5.5)
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV02", course_code="C1", attempt_no=1, exam_date="2026-10-01", score_hp=3.6, status="failed")
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV02", course_code="C1", attempt_no=2, exam_date="2026-10-10", score_hp=4.8, status="passed")
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV02", course_code="C1", attempt_no=3, exam_date="2026-10-20", score_hp=5.5, status="passed")
        # SV02: C2 1 attempt with special K -> left "K", right 0.0 (zero_in_gpa)
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV02", course_code="C2", attempt_no=1, exam_date="2026-10-05", score_hp=None, score_raw_text="K", status="special_k")

        # SV03: C1 K then 6.0 via normal record; C2 overridden to 10.0 via manual_overrides
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV03", course_code="C1", attempt_no=1, exam_date="2026-10-01", score_hp=None, score_raw_text="K", status="special_k")
        insert_exam_record(conn, batch_id=batch_id, class_key="XNTHK3", student_id="SV03", course_code="C1", attempt_no=2, exam_date="2026-10-15", score_hp=6.0, status="passed")
        upsert_manual_override(
            conn,
            class_key="XNTHK3",
            student_id="SV03",
            course_code="C2",
            attempt_no=1,
            override_score=10.0,
            override_status="passed",
            reason="Sửa ngoại lệ",
        )

        class_cfg = ClassConfig(
            class_key="XNTHK3",
            hk1=["C1"],
            hk2=["C2"],
            no_gpa=["PF1"],
        )
        catalog = {
            "C1": CourseEntry("C1", "Môn 1", "Môn 1", credits=3.0, score_type="numeric", is_gpa_counted=True),
            "C2": CourseEntry("C2", "Môn 2", "Môn 2", credits=2.0, score_type="numeric", is_gpa_counted=True),
            "PF1": CourseEntry("PF1", "GDTC", "GDTC", credits=None, score_type="pass_fail", is_gpa_counted=False),
        }
        report = calculate_class_report(
            conn,
            class_cfg,
            catalog,
            history_cfg=HistoryColumnConfig(
                mode="all_attempts",
                separator="; ",
                decimal_separator=".",
                show_when_single_attempt=False,
                special_display="keep_code",
                sort_by=["exam_date", "attempt_no"],
            ),
            gpa_cfg=GpaConfig(
                pass_threshold=4.0,
                round_gpa_decimals=1,
                ungraded_policy="treat_as_zero",
                special_k_policy="zero_in_gpa",
            ),
        )

        assert [s.student_id for s in report.students] == ["SV03", "SV01", "SV02"]
        by_id = {s.student_id: s for s in report.students}

        sv1 = by_id["SV01"]
        assert sv1.course_cells["C1"].history_text == ""
        assert sv1.course_cells["C1"].final_value == Decimal("7.5")
        assert sv1.course_cells["PF1"].history_text == "KĐ; Đ"
        assert sv1.course_cells["PF1"].final_value == "Đ"
        assert sv1.year_gpa == Decimal("4.5")  # (7.5*3 + 0*2)/5

        sv2 = by_id["SV02"]
        assert sv2.course_cells["C1"].history_text == "3.6; 4.8; 5.5"
        assert sv2.course_cells["C1"].final_value == Decimal("5.5")
        assert sv2.course_cells["C2"].history_text == "K"
        assert sv2.course_cells["C2"].final_value == Decimal("0.0")

        sv3 = by_id["SV03"]
        assert sv3.course_cells["C1"].history_text == "K; 6.0"
        assert sv3.course_cells["C1"].final_value == Decimal("6.0")
        assert sv3.course_cells["C2"].final_value == Decimal("10.0")
        assert sv3.year_gpa == Decimal("7.6")  # (6.0*3 + 10.0*2)/5
    finally:
        conn.close()
