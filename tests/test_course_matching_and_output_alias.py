"""Failed-first tests for Module 020: input single source of truth, output_alias, 2-tier matching, and Menu 6."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
import pytest

from gradeflow.calculator import calculate_class_report
from gradeflow.cli import handle_extract_example, handle_import, main
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    GpaConfig,
    HistoryColumnConfig,
    OutputConfig,
    load_class_config,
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
from gradeflow.exporter import export_class_report
from gradeflow.importer import sync_courses_catalog_from_sheets
from gradeflow.messages import cli as cli_messages
from gradeflow.parsers.output_example import (
    extract_example_credits,
    match_course_code,
    match_course_code_relative,
    plan_example_credit_updates,
)
from gradeflow.parsers.score_sheet import parse_score_sheet
from tests.fixtures.score_sheet_factory import create_numeric_score_sheet

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_example_xlsx(path: Path, columns: list[tuple[str, float | None]]) -> Path:
    """Build a synthetic output_example workbook with merged 2-column course headers and Row 5 credits."""
    wb = Workbook()
    ws = wb.active
    ws.cell(4, 1, "STT")
    ws.cell(4, 2, "Mã SV")
    ws.cell(4, 3, "Họ và tên")
    ws.cell(5, 3, "Số ĐVHT")
    col = 4
    for title, credits in columns:
        ws.cell(4, col, title)
        ws.merge_cells(start_row=4, start_column=col, end_row=4, end_column=col + 1)
        if credits is not None:
            ws.cell(5, col + 1, credits)
        col += 2
    ws.cell(4, col, "TBC Kỳ 1")
    wb.save(path)
    wb.close()
    return path


def test_courses_example_toml_is_clean_without_fake_codes() -> None:
    """config/courses.example.toml ships clean (empty) with no pre-seeded fake course codes."""
    catalog = load_courses_catalog(REPO_ROOT / "config" / "courses.example.toml")
    assert catalog == {}


def test_output_alias_round_trip_preserved_on_sync_and_used_in_export(tmp_path: Path) -> None:
    """output_alias persists in courses.toml, survives input sync, and takes priority in Row 4 export header."""
    catalog_path = tmp_path / "courses.toml"
    save_courses_catalog(
        catalog_path,
        {
            "PHYL00": CourseEntry(
                course_code="PHYL00",
                official_name="TRIẾT HỌC CŨ",
                display_name="Triết học cũ",
                aliases=["Triết học cũ"],
                credits=3.0,
                score_type="numeric",
                is_gpa_counted=True,
                output_alias="Triết học",
            )
        },
    )

    reloaded = load_courses_catalog(catalog_path)
    assert reloaded["PHYL00"].output_alias == "Triết học"

    sheet = parse_score_sheet(
        create_numeric_score_sheet(
            tmp_path / "PHYL00.xlsx",
            course_title="TRIẾT HỌC MÁC - LÊ NIN",
            object_code="PHYL00.2627.TEST1",
        )
    )
    updated, _ = sync_courses_catalog_from_sheets(catalog_path, [sheet])
    assert updated["PHYL00"].official_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert updated["PHYL00"].output_alias == "Triết học"

    # Verify export Row 4 uses output_alias instead of official_name/display_name.
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        b_id = insert_import_batch(
            conn,
            class_key="TEST1",
            file_role="score_sheet",
            file_name="PHYL00.xlsx",
            file_sha256="h1",
            object_code="PHYL00.2627.TEST1",
            course_code="PHYL00",
            academic_year="2627",
            class_code="TEST1",
            extra_tags=None,
            exam_date="2026-10-01",
            attempt_no=1,
        )
        upsert_course(conn, "PHYL00", "TRIẾT HỌC MÁC - LÊ NIN", "TRIẾT HỌC MÁC - LÊ NIN", 3.0, "numeric", True)
        upsert_student(conn, "SV01", "Nguyễn Văn A", group_no="01", source_priority=30)
        insert_exam_record(
            conn,
            batch_id=b_id,
            class_key="TEST1",
            student_id="SV01",
            course_code="PHYL00",
            attempt_no=1,
            exam_date="2026-10-01",
            score_hp=8.0,
            status="passed",
        )
        report = calculate_class_report(
            conn,
            ClassConfig(class_key="TEST1", hk1=["PHYL00"], hk2=[]),
            updated,
            history_cfg=HistoryColumnConfig("all_attempts", "; ", ".", False, "keep_code", ["exam_date", "attempt_no"]),
            gpa_cfg=GpaConfig(4.0, 1, "treat_as_zero", "zero_in_gpa"),
        )
    finally:
        conn.close()

    out_path = export_class_report(
        report,
        REPO_ROOT / "templates" / "output_template.xlsx",
        tmp_path / "out",
        OutputConfig("values", False, "{class_key}_{date}_{count:02d}.xlsx", "{class_key}", False, ["group_no", "full_name", "student_id"]),
        date_str="20261227",
    )
    wb = load_workbook(out_path)
    try:
        assert wb.active.cell(4, 7).value == "Triết học"
    finally:
        wb.close()


def test_input_single_source_of_truth_replaces_stale_duplicate_name_code(tmp_path: Path) -> None:
    """Real input code LANG01 replaces stale ENG01 with matching name while keeping other classes' real courses."""
    catalog_path = tmp_path / "courses.toml"
    classes_dir = tmp_path / "classes"
    save_courses_catalog(
        catalog_path,
        {
            "ENG01": CourseEntry(
                course_code="ENG01",
                official_name="NGOẠI NGỮ 1",
                display_name="Ngoại ngữ 1",
                aliases=["Ngoại ngữ 1"],
                credits=3.0,
                score_type="numeric",
                is_gpa_counted=True,
                output_alias="Ngoại ngữ 1",
            ),
            "GENB03": CourseEntry(
                course_code="GENB03",
                official_name="SINH HỌC VÀ DI TRUYỀN",
                display_name="Sinh học & Di truyền",
                aliases=["Sinh học & Di truyền"],
                credits=3.0,
                score_type="numeric",
                is_gpa_counted=True,
            ),
        },
    )
    save_class_config(
        classes_dir / "XNTHK3.toml",
        ClassConfig(class_key="XNTHK3", hk1=["ENG01", "GENB03"], hk2=[]),
    )

    sheet = parse_score_sheet(
        create_numeric_score_sheet(
            tmp_path / "LANG01.xlsx",
            course_title="NGOẠI NGỮ 1",
            object_code="LANG01.2627.PHCNK3",
        )
    )
    updated, _ = sync_courses_catalog_from_sheets(catalog_path, [sheet], classes_dir=classes_dir)
    assert "ENG01" not in updated
    assert "LANG01" in updated
    assert updated["LANG01"].credits == 3.0
    assert updated["LANG01"].output_alias == "Ngoại ngữ 1"
    # Other class's real course with distinct name is preserved.
    assert "GENB03" in updated
    # Existing class config updated ENG01 -> LANG01 in place.
    xn_cfg = load_class_config(classes_dir / "XNTHK3.toml")
    assert xn_cfg.hk1 == ["LANG01", "GENB03"]


def test_tier1_auto_match_by_input_name_or_output_alias_fills_missing_credits(tmp_path: Path) -> None:
    """Tier 1 auto-matches by input official_name OR output_alias and fills missing credits."""
    ex_path = _make_example_xlsx(
        tmp_path / "ex.xlsx",
        [("Ngoại ngữ 1", 3.0), ("Triết học", 3.0), ("Hoá học", 4.0)],
    )
    entries = extract_example_credits(ex_path)
    catalog = {
        "LANG01": CourseEntry("LANG01", "NGOẠI NGỮ 1", "NGOẠI NGỮ 1", aliases=[], credits=None),
        "PHYL00": CourseEntry(
            "PHYL00",
            "TRIẾT HỌC MÁC - LÊ NIN",
            "TRIẾT HỌC MÁC - LÊ NIN",
            aliases=[],
            credits=None,
            output_alias="Triết học",
        ),
        "CHEM01": CourseEntry("CHEM01", "HOÁ HỌC", "Hoá học", aliases=[], credits=2.0),
    }

    assert match_course_code("Ngoại ngữ 1", catalog) == ["LANG01"]
    assert match_course_code("Triết học", catalog) == ["PHYL00"]

    plan = plan_example_credit_updates(entries, catalog, class_course_codes={"LANG01", "PHYL00", "CHEM01"})
    fill_map = {item.course_code: item for item in plan.auto_fills}
    assert set(fill_map.keys()) == {"LANG01", "PHYL00"}
    assert fill_map["LANG01"].example_credits == 3.0
    assert fill_map["PHYL00"].example_credits == 3.0
    assert len(plan.conflicts) == 1
    assert plan.conflicts[0].course_code == "CHEM01"
    assert plan.conflicts[0].example_credits == 4.0
    assert plan.conflicts[0].catalog_credits == 2.0


def test_tier2_relative_match_blocks_number_mismatch_and_requires_confirmation(tmp_path: Path) -> None:
    """Relative matching blocks NN1 vs NN2 and prompts user with explicit Vietnamese message for PHYL00."""
    catalog = {
        "LANG02": CourseEntry("LANG02", "NGOẠI NGỮ 2", "NGOẠI NGỮ 2", aliases=[], credits=None),
        "PHYL00": CourseEntry("PHYL00", "TRIẾT HỌC MÁC - LÊ NIN", "TRIẾT HỌC MÁC - LÊ NIN", aliases=[], credits=None),
    }
    assert match_course_code_relative("Ngoại ngữ 1", catalog) == []
    assert match_course_code_relative("Triết học", catalog) == ["PHYL00"]

    # Build a workspace to test interactive confirmation, non-TTY skip, and --yes auto-accept.
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(tmp_path / "config" / "courses.toml", catalog)
    save_class_config(
        tmp_path / "config" / "classes" / "PHCNK3.toml",
        ClassConfig(class_key="PHCNK3", hk1=["PHYL00"], hk2=[]),
    )
    ex_dir = tmp_path / "input" / "PHCNK3" / "output_example"
    ex_dir.mkdir(parents=True)
    _make_example_xlsx(ex_dir / "sample.xlsx", [("Triết học", 3.0)])

    # 1) Non-TTY without --yes does NOT silently overwrite relative match.
    with patch("gradeflow.cli.sys.stdin.isatty", return_value=False):
        assert handle_extract_example(class_key="PHCNK3", root_dir=tmp_path, auto_yes=False) == 0
    assert load_courses_catalog(tmp_path / "config" / "courses.toml")["PHYL00"].credits is None

    # 2) Interactive TTY asks gum_confirm with exact course code, input name, and example name.
    prompts_seen: list[str] = []

    def fake_confirm(msg: str, **_kwargs) -> bool:
        prompts_seen.append(msg)
        return True

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_confirm", side_effect=fake_confirm),
    ):
        assert handle_extract_example(class_key="PHCNK3", root_dir=tmp_path, auto_yes=False) == 0

    assert len(prompts_seen) == 1
    assert "PHYL00" in prompts_seen[0]
    assert "TRIẾT HỌC MÁC - LÊ NIN" in prompts_seen[0]
    assert "Triết học" in prompts_seen[0]
    after = load_courses_catalog(tmp_path / "config" / "courses.toml")["PHYL00"]
    assert after.credits == 3.0
    assert after.output_alias == "Triết học"
    assert "Triết học" in after.aliases

    # 3) Reset and verify --yes accepts single relative candidate non-interactively.
    save_courses_catalog(tmp_path / "config" / "courses.toml", catalog)
    with patch("gradeflow.cli.sys.stdin.isatty", return_value=False):
        assert handle_extract_example(class_key="PHCNK3", root_dir=tmp_path, auto_yes=True) == 0
    after_yes = load_courses_catalog(tmp_path / "config" / "courses.toml")["PHYL00"]
    assert after_yes.credits == 3.0
    assert after_yes.output_alias == "Triết học"


def test_courses_cli_and_tui_edit_credits_and_output_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`gradeflow courses` CLI and TUI support editing credits and output_alias ('Sửa tên môn trên báo cáo đầu ra')."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "MILI01": CourseEntry("MILI01", "GIÁO DỤC QUỐC PHÒNG 1", "GIÁO DỤC QUỐC PHÒNG 1", credits=None),
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "PHCNK3.toml",
        ClassConfig(class_key="PHCNK3", hk1=["MILI01"], hk2=[], input_courses=["MILI01"]),
    )
    monkeypatch.chdir(tmp_path)

    # Non-interactive CLI flags (credits must be a positive integer)
    assert main(["courses", "PHCNK3", "--course", "MILI01", "--credits", "2", "--output-alias", "GDQP 1"]) == 0
    cat = load_courses_catalog(tmp_path / "config" / "courses.toml")
    assert cat["MILI01"].credits == 2.0
    assert cat["MILI01"].output_alias == "GDQP 1"

    # Invalid credits (<= 0 or decimal) rejected with exit code 2
    assert main(["courses", "PHCNK3", "--course", "MILI01", "--credits", "0"]) == 2
    assert main(["courses", "PHCNK3", "--course", "MILI01", "--credits", "2,5"]) == 2

    # Reset output_alias via 'default'
    assert main(["courses", "PHCNK3", "--course", "MILI01", "--output-alias", "default"]) == 0
    assert load_courses_catalog(tmp_path / "config" / "courses.toml")["MILI01"].output_alias is None

    # Interactive TUI exposes both credits and 'Sửa tên môn trên báo cáo đầu ra' with Vietnamese previews.
    assert "credits" in cli_messages.COURSES_DETAIL_PREVIEWS
    assert "output_alias" in cli_messages.COURSES_DETAIL_PREVIEWS
    assert "Triết học" in cli_messages.COURSES_DETAIL_PREVIEWS["output_alias"]

    seen_menus: list[list[str]] = []
    choices = iter(["MILI01\t", "credits\t", "output_alias\t", "back\t", "back\t"])
    inputs = iter(["3", "GDQP I"])

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda items, **kw: (seen_menus.append(items), next(choices))[1]),
        patch("gradeflow.cli.gum_input", side_effect=lambda *_a, **_kw: next(inputs)),
    ):
        assert main(["courses", "PHCNK3"]) == 0

    detail_menu_text = "\n".join(seen_menus[1])
    assert "credits\t" in detail_menu_text
    assert "output_alias\t" in detail_menu_text
    assert "Sửa tên môn trên báo cáo đầu ra" in detail_menu_text

    cat_after = load_courses_catalog(tmp_path / "config" / "courses.toml")
    assert cat_after["MILI01"].credits == 3.0
    assert cat_after["MILI01"].output_alias == "GDQP I"


def test_class_placeholder_columns_render_and_promote_on_import(tmp_path: Path) -> None:
    """Placeholder output_alias columns in class config render empty columns and promote to real codes on import."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "input" / "XNTEST").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "PHYL00": CourseEntry("PHYL00", "TRIẾT HỌC MÁC - LÊ NIN", "Triết học", credits=3.0, output_alias="Triết học"),
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "XNTEST.toml",
        ClassConfig(
            class_key="XNTEST",
            hk1=["PHYL00", "Ngoại ngữ 1", "An toàn PXN"],
            hk2=["GDTC I,II"],
            credit_overrides={"Ngoại ngữ 1": 3.0, "An toàn PXN": 2.0},
        ),
    )

    # Import a real LANG01 sheet ("NGOẠI NGỮ 1") -> promotes placeholder "Ngoại ngữ 1" to "LANG01" at index 1!
    create_numeric_score_sheet(
        tmp_path / "input" / "XNTEST" / "LANG01.xlsx",
        course_title="NGOẠI NGỮ 1",
        object_code="LANG01.2627.XNTEST",
    )
    assert handle_import(class_key="XNTEST", root_dir=tmp_path) == 0

    cls_cfg = load_class_config(tmp_path / "config" / "classes" / "XNTEST.toml")
    # Placeholder 'Ngoại ngữ 1' promoted to 'LANG01', while stale entries absent from input/ are pruned.
    assert cls_cfg.input_courses == ["LANG01"]
    assert cls_cfg.hk1 == ["LANG01"]
    assert cls_cfg.hk2 == []
    assert "Ngoại ngữ 1" not in cls_cfg.credit_overrides
    cat = load_courses_catalog(tmp_path / "config" / "courses.toml")
    assert cat["LANG01"].credits == 3.0
    assert cat["LANG01"].output_alias == "Ngoại ngữ 1"


def test_interactive_extract_prompts_for_missing_credits_or_pass_fail(tmp_path: Path) -> None:
    """When interactive extract-example leaves a numeric course without credits, user can set ĐVHT or pass_fail immediately."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "LANG01": CourseEntry("LANG01", "NGOẠI NGỮ 1", "NGOẠI NGỮ 1", credits=None),
            "MILI01": CourseEntry("MILI01", "GIÁO DỤC QUỐC PHÒNG 1", "GIÁO DỤC QUỐC PHÒNG 1", credits=None),
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "PHCNK3.toml",
        ClassConfig(
            class_key="PHCNK3",
            hk1=["LANG01", "MILI01"],
            hk2=[],
            input_courses=["LANG01", "MILI01"],
        ),
    )
    ex_dir = tmp_path / "input" / "PHCNK3" / "output_example"
    ex_dir.mkdir(parents=True)
    _make_example_xlsx(ex_dir / "sample.xlsx", [("Ngoại ngữ 1", 3.0)])

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_choose", return_value="Chuyển môn sang pass_fail (Đ/KĐ, không tính TBC)"),
    ):
        assert handle_extract_example(class_key="PHCNK3", root_dir=tmp_path) == 0

    cat = load_courses_catalog(tmp_path / "config" / "courses.toml")
    assert cat["LANG01"].credits == 3.0
    assert cat["LANG01"].output_alias == "Ngoại ngữ 1"
    assert cat["MILI01"].score_type == "pass_fail"
    assert cat["MILI01"].is_gpa_counted is False


def test_unconfigured_course_not_in_courses_toml_never_added_and_prompts_blank_column_export(
    tmp_path: Path,
) -> None:
    """Course absent from courses.toml/input is never added to courses.toml:
    - Non-TTY or declining confirm -> raises contextual ExportError (exit code 1).
    - Interactive TTY confirming Yes -> exports with blank column in its semester (no credits, no CF, untouched courses.toml).
    - Real courses in courses.toml missing credits (MILI01) still get the normal ĐVHT/pass_fail prompt.
    """
    from gradeflow.cli import handle_export
    from gradeflow.errors import ExportError

    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "templates").mkdir(parents=True)
    (tmp_path / "templates" / "output_template.xlsx").write_bytes(
        (REPO_ROOT / "templates" / "output_template.xlsx").read_bytes()
    )
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "PHYL00": CourseEntry("PHYL00", "TRIẾT HỌC", "Triết học", credits=3.0),
            "MILI01": CourseEntry("MILI01", "GDQP 1", "GDQP 1", credits=None),
        },
    )
    # GDTC I,II is NOT in courses.toml or DB and has NO credit_overrides -> invalid/unconfigured.
    # 'An toàn PXN' is NOT in courses.toml or DB but HAS credit_overrides=2 -> keeps old behavior (valid!).
    # MILI01 IS in courses.toml with credits=None -> normal ĐVHT/pass_fail prompt.
    save_class_config(
        tmp_path / "config" / "classes" / "TESTCLASS2.toml",
        ClassConfig(
            class_key="TESTCLASS2",
            hk1=["PHYL00", "MILI01", "An toàn PXN"],
            hk2=["GDTC I,II"],
            credit_overrides={"An toàn PXN": 2.0},
        ),
    )
    conn = connect_database(tmp_path / "data" / "TESTCLASS2" / "grades.db")
    initialize_schema(conn)
    upsert_course(conn, "PHYL00", "TRIẾT HỌC", "Triết học", 3.0, "numeric", True)
    upsert_student(conn, "SV01", "Nguyễn Văn A", group_no="01", source_priority=30)
    b1 = insert_import_batch(conn, class_key="TESTCLASS2", file_role="score_sheet", file_name="p.xlsx", file_sha256="h1", course_code="PHYL00", attempt_no=1)
    insert_exam_record(conn, batch_id=b1, class_key="TESTCLASS2", student_id="SV01", course_code="PHYL00", attempt_no=1, exam_date="2026-10-01", score_hp=8.0, status="passed")
    conn.commit()
    conn.close()

    # 1) Interactive TTY: MILI01 gets gum_choose (set 2 ĐVHT); GDTC I,II does NOT get gum_choose,
    #    instead gets gum_confirm -> declining raises contextual ExportError and leaves courses.toml clean.
    choose_headers: list[str] = []
    confirm_prompts: list[str] = []

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_choose", side_effect=lambda _o, *, header="", **_kw: (choose_headers.append(header), "Nhập Số ĐVHT ngay")[1]),
        patch("gradeflow.cli.gum_input", return_value="2"),
        patch("gradeflow.cli.gum_confirm", side_effect=lambda msg, **_kw: (confirm_prompts.append(msg), False)[1]),
    ):
        with pytest.raises(ExportError) as exc_info:
            handle_export(class_key="TESTCLASS2", mode_override="values", root_dir=tmp_path, no_open=True)

    assert len(choose_headers) == 1 and "MILI01" in choose_headers[0]
    assert "GDTC I,II" not in choose_headers[0]
    assert len(confirm_prompts) == 1 and "GDTC I,II" in confirm_prompts[0]
    assert "GDTC I,II" in str(exc_info.value)
    assert "courses.toml" in str(exc_info.value)
    cat_after_decline = load_courses_catalog(tmp_path / "config" / "courses.toml")
    assert "GDTC I,II" not in cat_after_decline
    assert cat_after_decline["MILI01"].credits == 2.0

    # 2) Non-TTY: raises contextual ExportError directly (never prompts, never mutates courses.toml).
    with patch("gradeflow.cli.sys.stdin.isatty", return_value=False):
        with pytest.raises(ExportError) as exc_non_tty:
            handle_export(class_key="TESTCLASS2", mode_override="values", root_dir=tmp_path, no_open=True)
    assert "GDTC I,II" in str(exc_non_tty.value)
    assert "input" in str(exc_non_tty.value).lower()
    assert "GDTC I,II" not in load_courses_catalog(tmp_path / "config" / "courses.toml")

    # 3) Interactive TTY confirming Yes -> exports cleanly with GDTC I,II as an empty HK2 column (no credits, no CF, not added to courses.toml).
    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_confirm", return_value=True),
    ):
        out_path = handle_export(class_key="TESTCLASS2", mode_override="values", root_dir=tmp_path, no_open=True)

    assert out_path.is_file()
    assert "GDTC I,II" not in load_courses_catalog(tmp_path / "config" / "courses.toml")

    wb = load_workbook(out_path, data_only=False)
    try:
        ws = wb.active
        # HK1: PHYL00 (G:H=7,8), MILI01 (I:J=9,10), An toàn PXN (K:L=11,12, ĐVHT=2 from credit_overrides);
        # HK2: GDTC I,II (M:N=13,14, blank unconfigured column)
        assert ws.cell(4, 11).value == "An toàn PXN"
        assert ws.cell(5, 12).value == 2
        assert "An toàn PXN" not in load_courses_catalog(tmp_path / "config" / "courses.toml")

        assert ws.cell(4, 13).value == "GDTC I,II"
        assert ws.cell(4, 13).fill.fgColor.rgb == "FFFBD4B4"  # HK2 peach color
        assert ws.cell(5, 14).value is None  # no ĐVHT
        assert ws.cell(6, 13).value is None  # empty history
        assert ws.cell(6, 14).value is None  # empty score
        # No CF rule applied on blank unconfigured column N
        cf_sqrefs = {str(cf.sqref) for cf in ws.conditional_formatting}
        assert "N6" not in cf_sqrefs and "N6:N6" not in cf_sqrefs
    finally:
        wb.close()
