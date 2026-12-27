"""Failed-first tests for Module 011: ungraded_policy 3 modes, formula sync, fzf submenu, and all notice."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import shutil
from unittest.mock import patch

from openpyxl import load_workbook
import pytest

from gradeflow.calculator import calculate_class_report
from gradeflow.cli import _run_interactive_menu, handle_all
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    GpaConfig,
    HistoryColumnConfig,
    OutputConfig,
    load_rules_config,
)
from gradeflow.db import (
    connect_database,
    initialize_schema,
    insert_exam_record,
    insert_import_batch,
    upsert_course,
    upsert_student,
)
from gradeflow.errors import ConfigError
from gradeflow.exporter import export_class_report

REPO_ROOT = Path(__file__).resolve().parent.parent


def _setup_two_course_db(db_path: Path, *, include_course_b_sheet: bool) -> object:
    """Create a synthetic class DB with 2 students and 2 HK1 courses (A=2 credits, B=3 credits)."""
    conn = connect_database(db_path)
    initialize_schema(conn)

    upsert_course(conn, course_code="MON_A", official_name="Môn A", display_name="Môn A", credits=2.0, score_type="numeric", is_gpa_counted=True)
    upsert_course(conn, course_code="MON_B", official_name="Môn B", display_name="Môn B", credits=3.0, score_type="numeric", is_gpa_counted=True)
    upsert_student(conn, student_id="SV01", full_name="Nguyễn Văn A", dob="01/01/2004", group_no="1", class_label="L1", cohort="K3")
    upsert_student(conn, student_id="SV02", full_name="Trần Thị B", dob="02/02/2004", group_no="1", class_label="L1", cohort="K3")

    batch_a = insert_import_batch(
        conn,
        class_key="TEST1",
        file_role="score_sheet",
        file_name="mon_a.xlsx",
        file_sha256="sha_a",
        course_code="MON_A",
        attempt_no=1,
    )
    insert_exam_record(conn, batch_id=batch_a, class_key="TEST1", student_id="SV01", course_code="MON_A", attempt_no=1, exam_date="2025-01-10", score_hp=8.0, status="passed")
    insert_exam_record(conn, batch_id=batch_a, class_key="TEST1", student_id="SV02", course_code="MON_A", attempt_no=1, exam_date="2025-01-10", score_hp=8.0, status="passed")

    if include_course_b_sheet:
        batch_b = insert_import_batch(
            conn,
            class_key="TEST1",
            file_role="score_sheet",
            file_name="mon_b.xlsx",
            file_sha256="sha_b",
            course_code="MON_B",
            attempt_no=1,
        )
        # Only SV01 has a score in MON_B; SV02 is missing MON_B.
        insert_exam_record(conn, batch_id=batch_b, class_key="TEST1", student_id="SV01", course_code="MON_B", attempt_no=1, exam_date="2025-01-20", score_hp=6.0, status="passed")

    conn.commit()
    return conn


def _make_class_cfg() -> ClassConfig:
    return ClassConfig(
        class_key="TEST1",
        display_title="BẢNG ĐIỂM TEST1",
        cohort_label="Khóa K3",
        hk1=["MON_A", "MON_B"],
        hk2=[],
        no_gpa=[],
    )


def _make_catalog() -> dict[str, CourseEntry]:
    return {
        "MON_A": CourseEntry(course_code="MON_A", official_name="Môn A", display_name="Môn A", credits=2.0),
        "MON_B": CourseEntry(course_code="MON_B", official_name="Môn B", display_name="Môn B", credits=3.0),
    }


def test_config_accepts_three_policies_and_updates_in_place_preserving_comments(tmp_path: Path) -> None:
    """config.py supports exclude_class_ungraded and update_ungraded_policy preserves comments."""
    from gradeflow.config import update_ungraded_policy

    rules_path = tmp_path / "rules.toml"
    rules_path.write_text((REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"), encoding="utf-8")

    update_ungraded_policy(rules_path, "exclude_class_ungraded")
    loaded = load_rules_config(rules_path)
    assert loaded.gpa.ungraded_policy == "exclude_class_ungraded"
    raw = rules_path.read_text(encoding="utf-8")
    assert "# " in raw  # Vietnamese comments preserved

    with pytest.raises(ConfigError):
        update_ungraded_policy(rules_path, "invalid_mode")


def test_exclude_class_ungraded_skips_course_when_no_score_sheet_for_class(tmp_path: Path) -> None:
    """When MON_B has no imported score sheet in the class, exclude_class_ungraded drops MON_B from denom."""
    conn = _setup_two_course_db(tmp_path / "grades.db", include_course_b_sheet=False)
    try:
        report = calculate_class_report(
            conn,
            _make_class_cfg(),
            _make_catalog(),
            history_cfg=HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"]),
            gpa_cfg=GpaConfig(4.0, 1, "exclude_class_ungraded", "zero_in_gpa"),
        )
    finally:
        conn.close()

    by_id = {s.student_id: s for s in report.students}
    assert by_id["SV01"].hk1_gpa == Decimal("8.0")
    assert by_id["SV02"].hk1_gpa == Decimal("8.0")


def test_exclude_class_ungraded_treats_missing_student_as_zero_once_sheet_exists(tmp_path: Path) -> None:
    """Once MON_B has an imported score sheet, SV02 missing MON_B gets 0 in exclude_class_ungraded."""
    conn = _setup_two_course_db(tmp_path / "grades.db", include_course_b_sheet=True)
    try:
        hist = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
        rep_class = calculate_class_report(
            conn, _make_class_cfg(), _make_catalog(), history_cfg=hist,
            gpa_cfg=GpaConfig(4.0, 1, "exclude_class_ungraded", "zero_in_gpa"),
        )
        rep_student = calculate_class_report(
            conn, _make_class_cfg(), _make_catalog(), history_cfg=hist,
            gpa_cfg=GpaConfig(4.0, 1, "exclude_from_denom", "zero_in_gpa"),
        )
        rep_zero = calculate_class_report(
            conn, _make_class_cfg(), _make_catalog(), history_cfg=hist,
            gpa_cfg=GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa"),
        )
    finally:
        conn.close()

    # SV01 has A=8.0 (2cr), B=6.0 (3cr) -> (16+18)/5 = 6.8 in all 3 modes.
    for rep in (rep_class, rep_student, rep_zero):
        assert {s.student_id: s for s in rep.students}["SV01"].hk1_gpa == Decimal("6.8")

    # SV02 has A=8.0 (2cr), missing B (3cr):
    # - treat_as_zero & exclude_class_ungraded -> (16 + 0)/5 = 3.2
    # - exclude_from_denom -> 16/2 = 8.0
    assert {s.student_id: s for s in rep_class.students}["SV02"].hk1_gpa == Decimal("3.2")
    assert {s.student_id: s for s in rep_zero.students}["SV02"].hk1_gpa == Decimal("3.2")
    assert {s.student_id: s for s in rep_student.students}["SV02"].hk1_gpa == Decimal("8.0")


def test_exporter_formula_mode_adapts_to_all_three_policies(tmp_path: Path) -> None:
    """Formula mode writes fixed denom for treat_as_zero, SUMIF for exclude_from_denom, and graded-only denom for exclude_class_ungraded."""
    template = REPO_ROOT / "templates" / "output_template.xlsx"
    out_cfg = OutputConfig(
        value_mode="formula",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=False,
        sort_students_by=["group_no", "full_name", "student_id"],
    )
    hist = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])

    # Case 1: MON_B has NO score sheet -> test exclude_class_ungraded vs exclude_from_denom vs treat_as_zero.
    conn = _setup_two_course_db(tmp_path / "grades.db", include_course_b_sheet=False)
    try:
        formulas: dict[str, str] = {}
        row5_credits: dict[str, tuple[object, object]] = {}
        for policy in ("treat_as_zero", "exclude_from_denom", "exclude_class_ungraded"):
            rep = calculate_class_report(
                conn, _make_class_cfg(), _make_catalog(), history_cfg=hist,
                gpa_cfg=GpaConfig(4.0, 1, policy, "zero_in_gpa"),
            )
            out_path = export_class_report(rep, template, tmp_path / policy, out_cfg, mode_override="formula", date_str="20260101")
            wb = load_workbook(out_path, data_only=False)
            ws = wb.active
            # HK1 courses: MON_A at cols G(7),H(8); MON_B at cols I(9),J(10); blank hk2 at K,L; sum_hk1 at M(13) (empty no_gpa omitted on 17-col template)
            row5_credits[policy] = (ws.cell(5, 8).value, ws.cell(5, 10).value)
            formulas[policy] = str(ws.cell(6, 13).value)
            wb.close()
    finally:
        conn.close()

    # Row 5 still displays full course credits (2 and 3) in all policies.
    for policy in ("treat_as_zero", "exclude_from_denom", "exclude_class_ungraded"):
        assert row5_credits[policy] == (2, 3)

    assert "/M5" in formulas["treat_as_zero"]
    assert "SUMIF(" in formulas["exclude_from_denom"]
    # For exclude_class_ungraded with only MON_A graded (col H), denominator must only include H5 (not J5).
    assert "H5" in formulas["exclude_class_ungraded"]
    assert "J5" not in formulas["exclude_class_ungraded"].split("/", 1)[1]


def test_interactive_menu_switches_ungraded_policy_and_loops_back(tmp_path: Path) -> None:
    """Main menu displays current policy, opens fzf submenu with preview, saves rules.toml, and loops back."""
    (tmp_path / "config").mkdir()
    rules_path = tmp_path / "config" / "rules.toml"
    shutil.copy2(REPO_ROOT / "config" / "rules.example.toml", rules_path)
    (tmp_path / "input" / "TEST1").mkdir(parents=True)

    calls: list[dict[str, object]] = []
    responses = iter([
        "policy\tChuyển đổi cách tính điểm",
        "exclude_class_ungraded\tBỏ qua môn chưa thi cả lớp",
        "exit\tThoát",
    ])

    def fake_fzf(items: list[str], *, prompt: str = "> ", header: str | None = None, preview_cmd: str | None = None, root_dir: Path | None = None) -> str:
        calls.append({"items": items, "prompt": prompt, "header": header, "preview_cmd": preview_cmd})
        return next(responses)

    with patch("gradeflow.cli.fzf_select_one", side_effect=fake_fzf):
        rc = _run_interactive_menu(tmp_path)

    assert rc == 0
    assert len(calls) == 3
    # First call: main menu includes policy item with current mode label.
    assert any(item.startswith("policy\t") for item in calls[0]["items"])
    # Second call: policy submenu includes all 3 policies and a non-empty preview_cmd.
    submenu_items = calls[1]["items"]
    assert any(i.startswith("treat_as_zero\t") for i in submenu_items)
    assert any(i.startswith("exclude_from_denom\t") for i in submenu_items)
    assert any(i.startswith("exclude_class_ungraded\t") for i in submenu_items)
    assert calls[1]["preview_cmd"]
    # Rules persisted to disk.
    assert load_rules_config(rules_path).gpa.ungraded_policy == "exclude_class_ungraded"


def test_handle_all_prints_active_policy_and_menu_hint_without_confirm(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """handle_all announces active ungraded_policy and menu hint without prompting the user."""
    (tmp_path / "config").mkdir()
    shutil.copy2(REPO_ROOT / "config" / "rules.example.toml", tmp_path / "config" / "rules.toml")
    (tmp_path / "input" / "TEST1").mkdir(parents=True)

    with (
        patch("gradeflow.cli.handle_import", return_value=0),
        patch("gradeflow.cli.handle_check", return_value=0),
        patch("gradeflow.cli.handle_export", return_value=tmp_path / "out.xlsx"),
        patch("gradeflow.cli.gum_confirm", side_effect=AssertionError("handle_all must not prompt confirm")),
        patch("gradeflow.cli.fzf_select_one", side_effect=AssertionError("handle_all must not prompt fzf")),
    ):
        rc = handle_all(class_key="TEST1", mode_override="values", root_dir=tmp_path)

    assert rc == 0
    out = capsys.readouterr().out
    assert "treat_as_zero" in out
    assert "Chuyển đổi cách tính điểm" in out
