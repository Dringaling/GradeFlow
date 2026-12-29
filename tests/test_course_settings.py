"""Failed-first tests for Module 015: course settings menu, pass_threshold, and weighted components."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
import pytest

from gradeflow.calculator import calculate_class_report
from gradeflow.cli import main
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    GpaConfig,
    HistoryColumnConfig,
    OutputConfig,
    load_courses_catalog,
    save_class_config,
    save_courses_catalog,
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
from gradeflow.parsers.score_sheet import parse_score_sheet

REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_component_sheet(
    path: Path,
    *,
    headers: list[str],
    rows: list[list[object]],
    object_code: str = "COMP01.2627.TEST1",
    official_name: str = "MÔN THÀNH PHẦN",
) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.append([f"KẾT QUẢ THI HỌC PHẦN: {official_name}"])
    ws.append([f"ĐỐI TƯỢNG: {object_code}"])
    ws.append(["LẦN THI: 1"])
    ws.append(["NGÀY THI: 15/01/2026"])
    ws.append(headers)
    for row in rows:
        ws.append(row)
    wb.save(path)
    wb.close()
    return path


def test_parse_computes_score_hp_from_weighted_components(tmp_path: Path) -> None:
    """When ĐIỂM HP and XẾP LOẠI are absent, compute score_hp from all % columns."""
    sheet_path = _write_component_sheet(
        tmp_path / "comp_ok.xlsx",
        headers=["MÃ SV", "Họ và tên", "Chuyên cần (10%)", "Thực hành (30%)", "Cuối kỳ (60%)"],
        rows=[
            ["SV01", "Nguyễn Văn A", 8, 7.5, 6],   # 0.8 + 2.25 + 3.6 = 6.65 -> 6.7 (ROUND_HALF_UP)
            ["SV02", "Trần Thị B", 5, 4, 3.5],     # 0.5 + 1.2 + 2.1 = 3.8
        ],
    )
    parsed = parse_score_sheet(sheet_path, pass_threshold=Decimal("5.0"))
    assert len(parsed.warnings) == 0
    assert parsed.score_type == "numeric"
    by_id = {r.student_id: r for r in parsed.records}
    assert by_id["SV01"].score_hp == Decimal("6.7")
    assert by_id["SV01"].status == "passed"
    assert by_id["SV02"].score_hp == Decimal("3.8")
    assert by_id["SV02"].status == "failed"


def test_parse_component_special_code_and_missing_value(tmp_path: Path) -> None:
    """Special code K/VT/CT keeps status without score_hp; blank cell emits warning."""
    sheet_path = _write_component_sheet(
        tmp_path / "comp_edge.xlsx",
        headers=["MÃ SV", "Họ và tên", "Chuyên cần (20%)", "Cuối kỳ (80%)"],
        rows=[
            ["SV01", "Nguyễn Văn A", 8, "K"],
            ["SV02", "Trần Thị B", 7, None],
            ["SV03", "Lê Văn C", "VT", 5],
        ],
    )
    parsed = parse_score_sheet(sheet_path)
    by_id = {r.student_id: r for r in parsed.records}
    assert by_id["SV01"].score_hp is None
    assert by_id["SV01"].status == "special_k"
    assert by_id["SV02"].score_hp is None
    assert by_id["SV03"].score_hp is None
    assert by_id["SV03"].status == "absent"
    assert any(w.issue_code == "missing_component_score" and w.student_id == "SV02" for w in parsed.warnings)


def test_parse_component_invalid_weights_emits_error(tmp_path: Path) -> None:
    """Component weights not summing to 100% emit an error warning and skip score_hp."""
    sheet_path = _write_component_sheet(
        tmp_path / "comp_bad_sum.xlsx",
        headers=["MÃ SV", "Họ và tên", "Chuyên cần (20%)", "Cuối kỳ (60%)"],
        rows=[["SV01", "Nguyễn Văn A", 8, 7]],
    )
    parsed = parse_score_sheet(sheet_path)
    assert parsed.records[0].score_hp is None
    assert any(w.severity == "error" and w.issue_code == "invalid_component_weights" for w in parsed.warnings)


def test_parse_component_no_weight_columns_emits_error(tmp_path: Path) -> None:
    """Missing ĐIỂM HP, XẾP LOẠI, and any % weight column emits an error warning."""
    sheet_path = _write_component_sheet(
        tmp_path / "comp_no_pct.xlsx",
        headers=["MÃ SV", "Họ và tên", "Chuyên cần", "Cuối kỳ"],
        rows=[["SV01", "Nguyễn Văn A", 8, 7]],
    )
    parsed = parse_score_sheet(sheet_path)
    assert parsed.records[0].score_hp is None
    assert any(w.severity == "error" and w.issue_code == "missing_component_weights" for w in parsed.warnings)


def test_courses_catalog_pass_threshold_roundtrip_and_validation(tmp_path: Path) -> None:
    """pass_threshold round-trips in courses.toml, is omitted when None, and validates 0..10."""
    catalog_path = tmp_path / "courses.toml"
    entries = {
        "MON_A": CourseEntry(
            course_code="MON_A",
            official_name="Môn A",
            display_name="Môn A",
            credits=2.0,
            score_type="pass_fail",
            is_gpa_counted=False,
            pass_threshold=5.0,
        ),
        "MON_B": CourseEntry(
            course_code="MON_B",
            official_name="Môn B",
            display_name="Môn B",
            credits=3.0,
            score_type="numeric",
            is_gpa_counted=True,
            pass_threshold=None,
        ),
    }
    save_courses_catalog(catalog_path, entries)
    raw = catalog_path.read_text(encoding="utf-8")
    assert "pass_threshold = 5" in raw
    loaded = load_courses_catalog(catalog_path)
    assert loaded["MON_A"].pass_threshold == 5.0
    assert loaded["MON_B"].pass_threshold is None

    bad_path = tmp_path / "bad_courses.toml"
    bad_path.write_text(
        '[MON_X]\nofficial_name = "X"\ndisplay_name = "X"\nscore_type = "numeric"\npass_threshold = 11.0\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_courses_catalog(bad_path)


def test_update_course_settings_syncs_is_gpa_counted_and_default_threshold(tmp_path: Path) -> None:
    """update_course_settings keeps score_type and is_gpa_counted 1-1 and supports resetting threshold."""
    from gradeflow.config import update_course_settings

    catalog_path = tmp_path / "courses.toml"
    save_courses_catalog(
        catalog_path,
        {
            "MON_A": CourseEntry(
                course_code="MON_A",
                official_name="Môn A",
                display_name="Môn A",
                credits=2.0,
                score_type="numeric",
                is_gpa_counted=True,
            )
        },
    )
    update_course_settings(catalog_path, "MON_A", score_type="pass_fail", pass_threshold=5.0)
    reloaded = load_courses_catalog(catalog_path)
    assert reloaded["MON_A"].score_type == "pass_fail"
    assert reloaded["MON_A"].is_gpa_counted is False
    assert reloaded["MON_A"].pass_threshold == 5.0

    # Reset pass_threshold to default (None) without changing score_type.
    update_course_settings(catalog_path, "MON_A", pass_threshold=None, update_threshold=True)
    reloaded2 = load_courses_catalog(catalog_path)
    assert reloaded2["MON_A"].score_type == "pass_fail"
    assert reloaded2["MON_A"].pass_threshold is None


def test_calculator_pass_fail_from_numeric_score_with_custom_threshold(tmp_path: Path) -> None:
    """Numeric score_hp stored in SQLite dynamically maps to Đ/KĐ using course pass_threshold."""
    conn = connect_database(tmp_path / "grades.db")
    initialize_schema(conn)
    upsert_course(conn, course_code="MON_PF", official_name="Môn PF", display_name="Môn PF", credits=2.0, score_type="numeric", is_gpa_counted=True)
    upsert_student(conn, student_id="SV01", full_name="Nguyễn Văn A", dob="01/01/2004", group_no="1", class_label="L1", cohort="K3")
    b1 = insert_import_batch(conn, class_key="TEST1", file_role="score_sheet", file_name="l1.xlsx", file_sha256="s1", course_code="MON_PF", attempt_no=1)
    b2 = insert_import_batch(conn, class_key="TEST1", file_role="score_sheet", file_name="l2.xlsx", file_sha256="s2", course_code="MON_PF", attempt_no=2)
    insert_exam_record(conn, batch_id=b1, class_key="TEST1", student_id="SV01", course_code="MON_PF", attempt_no=1, exam_date="2026-01-10", score_hp=4.5, status="passed")
    insert_exam_record(conn, batch_id=b2, class_key="TEST1", student_id="SV01", course_code="MON_PF", attempt_no=2, exam_date="2026-02-10", score_hp=6.0, status="passed")
    conn.commit()

    class_cfg = ClassConfig(class_key="TEST1", hk1=["MON_PF"], hk2=[])
    history_cfg = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
    gpa_cfg = GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa")

    catalog_5 = {
        "MON_PF": CourseEntry("MON_PF", "Môn PF", "Môn PF", credits=2.0, score_type="pass_fail", is_gpa_counted=False, pass_threshold=5.0)
    }
    rep5 = calculate_class_report(conn, class_cfg, catalog_5, history_cfg=history_cfg, gpa_cfg=gpa_cfg)
    assert rep5.students[0].course_cells["MON_PF"].history_text == "KĐ; Đ"
    assert rep5.students[0].course_cells["MON_PF"].final_value == "Đ"
    assert rep5.hk1_credits == Decimal("0")
    assert rep5.students[0].hk1_gpa is None

    catalog_4 = {
        "MON_PF": CourseEntry("MON_PF", "Môn PF", "Môn PF", credits=2.0, score_type="pass_fail", is_gpa_counted=False, pass_threshold=4.0)
    }
    rep4 = calculate_class_report(conn, class_cfg, catalog_4, history_cfg=history_cfg, gpa_cfg=gpa_cfg)
    assert rep4.students[0].course_cells["MON_PF"].history_text == "Đ; Đ"
    assert rep4.students[0].course_cells["MON_PF"].final_value == "Đ"
    conn.close()


def test_exporter_keeps_hk1_column_but_excludes_pass_fail_from_gpa_and_credits(tmp_path: Path) -> None:
    """A pass_fail course listed in hk1 stays in its HK1 column with blank row-5 credit and excluded from GPA."""
    conn = connect_database(tmp_path / "grades.db")
    initialize_schema(conn)
    upsert_course(conn, course_code="MON_PF", official_name="Môn PF", display_name="Môn PF", credits=None, score_type="pass_fail", is_gpa_counted=False)
    upsert_course(conn, course_code="MON_NUM", official_name="Môn Số", display_name="Môn Số", credits=3.0, score_type="numeric", is_gpa_counted=True)
    upsert_student(conn, student_id="SV01", full_name="Nguyễn Văn A", dob="01/01/2004", group_no="1", class_label="L1", cohort="K3")
    b1 = insert_import_batch(conn, class_key="TEST1", file_role="score_sheet", file_name="pf.xlsx", file_sha256="s1", course_code="MON_PF", attempt_no=1)
    b2 = insert_import_batch(conn, class_key="TEST1", file_role="score_sheet", file_name="num.xlsx", file_sha256="s2", course_code="MON_NUM", attempt_no=1)
    insert_exam_record(conn, batch_id=b1, class_key="TEST1", student_id="SV01", course_code="MON_PF", attempt_no=1, exam_date="2026-01-10", score_hp=5.5, status="passed")
    insert_exam_record(conn, batch_id=b2, class_key="TEST1", student_id="SV01", course_code="MON_NUM", attempt_no=1, exam_date="2026-01-12", score_hp=8.0, status="passed")
    conn.commit()

    class_cfg = ClassConfig(class_key="TEST1", display_title="TEST", cohort_label="K3", hk1=["MON_PF", "MON_NUM"], hk2=[])
    catalog = {
        "MON_PF": CourseEntry("MON_PF", "Môn PF", "Môn PF", credits=None, score_type="pass_fail", is_gpa_counted=False, pass_threshold=5.0),
        "MON_NUM": CourseEntry("MON_NUM", "Môn Số", "Môn Số", credits=3.0, score_type="numeric", is_gpa_counted=True),
    }
    history_cfg = HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"])
    gpa_cfg = GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa")
    report = calculate_class_report(conn, class_cfg, catalog, history_cfg=history_cfg, gpa_cfg=gpa_cfg)
    conn.close()

    assert report.hk1_credits == Decimal("3")
    assert report.students[0].hk1_gpa == Decimal("8.0")

    template_path = REPO_ROOT / "templates" / "output_template.xlsx"
    out_cfg = OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, ["group_no", "full_name", "student_id"])
    out_values = export_class_report(report, template_path, tmp_path / "out_v", out_cfg, mode_override="values", date_str="20260101")
    # On 17-col split template: G:H = MON_NUM (hk1_gpa), I:J = blank hk2 placeholder, K:L = MON_PF (hk1_no_gpa, green).
    wb_v = load_workbook(out_values, data_only=False)
    ws_v = wb_v.active
    assert ws_v.cell(4, 7).value == "Môn Số"
    assert ws_v.cell(5, 8).value == 3
    assert ws_v.cell(6, 8).value == 8.0
    assert ws_v.cell(4, 11).value == "Môn PF"
    assert ws_v.cell(4, 11).fill.fgColor.rgb == "FFC2D69B"
    assert ws_v.cell(5, 12).value is None
    assert ws_v.cell(6, 12).value == "Đ"
    wb_v.close()

    out_formula = export_class_report(report, template_path, tmp_path / "out_f", out_cfg, mode_override="formula", date_str="20260101")
    wb_f = load_workbook(out_formula, data_only=False)
    ws_f = wb_f.active
    assert ws_f.cell(5, 8).value == 3
    assert ws_f.cell(5, 12).value is None
    wb_f.close()


def _prepare_cli_workspace(tmp_path: Path) -> Path:
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "MON_A": CourseEntry("MON_A", "Môn A", "Môn A", credits=2.0, score_type="numeric", is_gpa_counted=True),
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "TEST1.toml",
        ClassConfig(class_key="TEST1", hk1=["MON_A"], hk2=[], input_courses=["MON_A"]),
    )
    return tmp_path


def test_cli_courses_noninteractive_updates_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`gradeflow courses TEST1 --course ... --score-type ... --pass-threshold ...` updates courses.toml."""
    ws = _prepare_cli_workspace(tmp_path)
    monkeypatch.chdir(ws)

    rc = main(["courses", "TEST1", "--course", "MON_A", "--score-type", "pass_fail", "--pass-threshold", "5,0"])
    assert rc == 0
    catalog = load_courses_catalog(ws / "config" / "courses.toml")
    assert catalog["MON_A"].score_type == "pass_fail"
    assert catalog["MON_A"].is_gpa_counted is False
    assert catalog["MON_A"].pass_threshold == 5.0

    rc2 = main(["courses", "TEST1", "--course", "MON_A", "--pass-threshold", "default"])
    assert rc2 == 0
    catalog2 = load_courses_catalog(ws / "config" / "courses.toml")
    assert catalog2["MON_A"].pass_threshold is None


def test_cli_courses_interactive_menu_with_back_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Interactive courses submenu supports selecting a course, editing both settings, and explicit Go Back."""
    ws = _prepare_cli_workspace(tmp_path)
    monkeypatch.chdir(ws)

    # Also add MON_DB only in SQLite to verify union of class config + DB courses.
    conn = connect_database(ws / "data" / "TEST1" / "grades.db")
    initialize_schema(conn)
    upsert_course(conn, course_code="MON_DB", official_name="Môn DB", display_name="Môn DB", credits=1.0, score_type="numeric", is_gpa_counted=True)
    conn.commit()
    conn.close()

    seen_menus: list[list[str]] = []
    choices = iter([
        "MON_A\t",          # Select MON_A in course list
        "score_type\t",     # Open score_type submenu
        "pass_fail\t",      # Switch to pass_fail
        "pass_threshold\t", # Open pass_threshold input
        "back\t",           # Go back from MON_A menu to course list
        "back\t",           # Go back from course list to caller
    ])

    def fake_fzf(items: list[str], **_kwargs) -> str:
        seen_menus.append(items)
        return next(choices)

    with patch("gradeflow.cli.fzf_select_one", side_effect=fake_fzf), patch(
        "gradeflow.cli.gum_input", return_value="5,5"
    ):
        rc = main(["courses", "TEST1"])

    assert rc == 0
    # Course list is strictly scoped to input_courses (MON_A only; DB-only MON_DB excluded) plus explicit back option.
    first_menu_text = "\n".join(seen_menus[0])
    assert "MON_A" in first_menu_text
    assert "MON_DB" not in first_menu_text
    assert "back\t" in first_menu_text
    # Every submenu includes an explicit back option.
    for menu in seen_menus:
        assert any(line.startswith("back\t") for line in menu)

    catalog = load_courses_catalog(ws / "config" / "courses.toml")
    assert catalog["MON_A"].score_type == "pass_fail"
    assert catalog["MON_A"].is_gpa_counted is False
    assert catalog["MON_A"].pass_threshold == 5.5


def test_pass_threshold_interactive_prints_prominent_global_scope_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Editing pass_threshold shows a prominent boxed warning before input confirming it affects all classes."""
    from gradeflow.messages import cli as cli_messages

    assert "courses.toml" in cli_messages.COURSES_DETAIL_PREVIEWS["pass_threshold"]
    assert "TẤT CẢ CÁC LỚP KHÁC" in cli_messages.COURSES_DETAIL_PREVIEWS["pass_threshold"]

    ws = _prepare_cli_workspace(tmp_path)
    monkeypatch.chdir(ws)

    choices = iter([
        "MON_A\t",
        "pass_threshold\t",
        "back\t",
        "back\t",
    ])
    output_before_input: list[str] = []

    def fake_gum_input(*_args, **_kwargs) -> str:
        output_before_input.append(capsys.readouterr().out)
        return "5.0"

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(choices)),
        patch("gradeflow.cli.gum_input", side_effect=fake_gum_input),
    ):
        rc = main(["courses", "TEST1"])

    assert rc == 0
    assert len(output_before_input) == 1
    banner = output_before_input[0]
    assert "╔" in banner and "╚" in banner
    assert "MON_A" in banner
    assert "TẤT CẢ CÁC LỚP KHÁC" in banner
    assert "config/courses.toml" in banner

    after_out = capsys.readouterr().out
    assert "TẤT CẢ CÁC LỚP" in after_out

