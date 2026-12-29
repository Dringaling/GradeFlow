"""Failed-first tests for Module 030: unique course_code identity, conflict guards, and last_used."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook
import pytest

from gradeflow.cli import handle_import
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    load_class_config,
    load_courses_catalog,
    save_class_config,
    save_courses_catalog,
)
from gradeflow.db import connect_database, initialize_schema, list_courses
from gradeflow.errors import ImportError_, UserCancelledError
from gradeflow.importer import (
    CourseCodeConflict,
    scan_input_course_usage,
    sync_courses_catalog_from_sheets,
)
from gradeflow.parsers.output_example import (
    extract_example_credits,
    match_course_code,
    plan_example_credit_updates,
)
from gradeflow.parsers.score_sheet import parse_score_sheet
from tests.fixtures.score_sheet_factory import create_numeric_score_sheet

REPO_ROOT = Path(__file__).resolve().parent.parent


def _bootstrap_rules(root_dir: Path) -> None:
    (root_dir / "config" / "classes").mkdir(parents=True, exist_ok=True)
    rules_dst = root_dir / "config" / "rules.toml"
    rules_dst.write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )


def _make_example_xlsx(path: Path, courses: list[tuple[str, float | None]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.cell(4, 1, "STT")
    ws.cell(4, 2, "Mã SV")
    ws.cell(4, 3, "Họ và tên")
    ws.cell(5, 3, "Số ĐVHT")
    col = 4
    for name, credits in courses:
        ws.merge_cells(start_row=4, start_column=col, end_row=4, end_column=col + 1)
        ws.cell(4, col, name)
        if credits is not None:
            ws.cell(5, col + 1, credits)
        col += 2
    ws.cell(4, col, "TBC Kỳ 1")
    wb.save(path)
    wb.close()
    return path


def test_same_official_name_different_code_keeps_both_courses_and_other_classes_untouched(
    tmp_path: Path,
) -> None:
    """Importing PHYL01 with the same official_name as PHYL00 keeps both entries and never edits other classes."""
    _bootstrap_rules(tmp_path)
    catalog_path = tmp_path / "config" / "courses.toml"
    classes_dir = tmp_path / "config" / "classes"
    save_courses_catalog(
        catalog_path,
        {
            "PHYL00": CourseEntry(
                course_code="PHYL00",
                official_name="TRIẾT HỌC MÁC - LÊ NIN",
                display_name="TRIẾT HỌC MÁC - LÊ NIN",
                aliases=["TRIẾT HỌC MÁC - LÊ NIN", "Triết học"],
                credits=3.0,
                score_type="numeric",
                is_gpa_counted=True,
                pass_threshold=4.0,
                output_alias="Triết học",
            ),
        },
    )
    save_class_config(
        classes_dir / "PHCNK3.toml",
        ClassConfig(class_key="PHCNK3", input_courses=["PHYL00"], hk1=["PHYL00"], hk2=[]),
    )
    save_class_config(
        classes_dir / "XNTHK3.toml",
        ClassConfig(class_key="XNTHK3", input_courses=["PHYL00"], hk1=["PHYL00"], hk2=[]),
    )
    phcn_before = (classes_dir / "PHCNK3.toml").read_text(encoding="utf-8")
    xnth_before = (classes_dir / "XNTHK3.toml").read_text(encoding="utf-8")

    # Existing class input file for PHYL00.
    create_numeric_score_sheet(
        tmp_path / "input" / "PHCNK3" / "PHYL00.xlsx",
        course_title="TRIẾT HỌC MÁC - LÊ NIN",
        object_code="PHYL00.2627.PHCNK3",
    )
    # New class input file using PHYL01 with the exact same official_name.
    create_numeric_score_sheet(
        tmp_path / "input" / "NEWCLS" / "PHYL01.xlsx",
        course_title="TRIẾT HỌC MÁC - LÊ NIN",
        object_code="PHYL01.2627.NEWCLS",
    )

    assert handle_import(class_key="NEWCLS", root_dir=tmp_path) == 0

    reloaded = load_courses_catalog(catalog_path)
    assert "PHYL00" in reloaded
    assert "PHYL01" in reloaded
    assert reloaded["PHYL00"].credits == 3.0
    assert reloaded["PHYL00"].output_alias == "Triết học"
    assert reloaded["PHYL00"].pass_threshold == 4.0
    assert reloaded["PHYL01"].credits is None
    assert reloaded["PHYL01"].output_alias is None
    assert reloaded["PHYL01"].last_used is not None
    assert datetime.fromisoformat(reloaded["PHYL01"].last_used).tzinfo is not None
    assert (classes_dir / "PHCNK3.toml").read_text(encoding="utf-8") == phcn_before
    assert (classes_dir / "XNTHK3.toml").read_text(encoding="utf-8") == xnth_before


def test_tier1_match_course_code_respects_scope_codes_for_single_global_match(
    tmp_path: Path,
) -> None:
    """When scope_codes is provided, Tier-1 never leaks to a course outside the active class."""
    catalog = {
        "PHYL00": CourseEntry(
            course_code="PHYL00",
            official_name="TRIẾT HỌC MÁC - LÊ NIN",
            display_name="TRIẾT HỌC MÁC - LÊ NIN",
            aliases=["Triết học"],
            credits=3.0,
            output_alias="Triết học",
        ),
        "PHYL01": CourseEntry(
            course_code="PHYL01",
            official_name="TRIẾT HỌC MÁC - LÊ NIN",
            display_name="TRIẾT HỌC MÁC - LÊ NIN",
            aliases=["TRIẾT HỌC MÁC - LÊ NIN"],
            credits=None,
            output_alias=None,
        ),
    }

    assert match_course_code("Triết học", catalog, scope_codes={"PHYL01"}) == []

    ex_path = _make_example_xlsx(tmp_path / "ex.xlsx", [("Triết học", 3.0)])
    extracted = extract_example_credits(ex_path)
    plan = plan_example_credit_updates(extracted, catalog, class_course_codes={"PHYL01"})
    assert plan.auto_fills == []
    assert len(plan.relative_matches) == 1
    assert plan.relative_matches[0].candidate_codes == ["PHYL01"]
    assert plan.relative_matches[0].reason == "relative"


def test_same_code_different_name_within_single_batch_aborts_immediately(
    tmp_path: Path,
) -> None:
    """Two sheets in the same class batch sharing course_code with different official_name abort import."""
    _bootstrap_rules(tmp_path)
    catalog_path = tmp_path / "config" / "courses.toml"
    save_courses_catalog(catalog_path, {})
    catalog_before = catalog_path.read_text(encoding="utf-8")

    create_numeric_score_sheet(
        tmp_path / "input" / "NEWCLS" / "PHYL00_A.xlsx",
        course_title="SINH LÝ HỌC",
        object_code="PHYL00.2627.NEWCLS",
    )
    create_numeric_score_sheet(
        tmp_path / "input" / "NEWCLS" / "PHYL00_B.xlsx",
        course_title="TRIẾT HỌC MÁC - LÊ NIN",
        object_code="PHYL00.2627.NEWCLS",
    )

    rc = handle_import(class_key="NEWCLS", root_dir=tmp_path)
    assert rc != 0
    assert catalog_path.read_text(encoding="utf-8") == catalog_before
    assert not (tmp_path / "data" / "NEWCLS" / "grades.db").exists()


def test_scan_input_course_usage_collects_classes_and_unreadable_files(tmp_path: Path) -> None:
    """Scanning input/ records valid course usage per class, skips temp files, and captures unreadable xlsx."""
    input_dir = tmp_path / "input"
    create_numeric_score_sheet(
        input_dir / "CLASS_A" / "PHYL00.xlsx",
        course_title="TRIẾT HỌC MÁC - LÊ NIN",
        object_code="PHYL00.2627.CLASS_A",
    )
    (input_dir / "CLASS_B").mkdir(parents=True)
    (input_dir / "CLASS_B" / "BROKEN.xlsx").write_bytes(b"not a valid xlsx file")
    (input_dir / "CLASS_B" / "~$TEMP.xlsx").write_bytes(b"office lock file")

    usage = scan_input_course_usage(input_dir, exclude_class_key="NEWCLS")
    assert usage.used_by_classes == {"PHYL00": {"CLASS_A"}}
    assert usage.unreadable_files == [("CLASS_B", "BROKEN.xlsx")]


def test_same_code_different_name_case_4a_clean_default_yes_resets_metadata(
    tmp_path: Path,
) -> None:
    """Case 4a (no other class, no broken files) prompts with default=True, shows ĐVHT, resets on Yes, aborts on No."""
    _bootstrap_rules(tmp_path)
    catalog_path = tmp_path / "config" / "courses.toml"
    initial_catalog = {
        "PHYL00": CourseEntry(
            course_code="PHYL00",
            official_name="SINH LÝ HỌC",
            display_name="Sinh lý học",
            aliases=["Sinh lý học"],
            credits=4.0,
            score_type="numeric",
            is_gpa_counted=True,
            pass_threshold=5.0,
            output_alias="Sinh lý",
        )
    }
    save_courses_catalog(catalog_path, initial_catalog)
    create_numeric_score_sheet(
        tmp_path / "input" / "NEWCLS" / "PHYL00.xlsx",
        course_title="TRIẾT HỌC MÁC - LÊ NIN",
        object_code="PHYL00.2627.NEWCLS",
    )
    _make_example_xlsx(
        tmp_path / "input" / "NEWCLS" / "output_example" / "ex.xlsx",
        [("Triết học", 3.0)],
    )

    seen_prompts: list[tuple[str, bool]] = []

    def _reject(prompt: str, *, default: bool = True, root_dir=None) -> bool:
        seen_prompts.append((prompt, default))
        return False

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_confirm", side_effect=_reject),
    ):
        rc_reject = handle_import(class_key="NEWCLS", root_dir=tmp_path)

    assert rc_reject == 0
    assert seen_prompts and seen_prompts[0][1] is True
    assert "3" in seen_prompts[0][0] or "ĐVHT" in seen_prompts[0][0]
    after_reject = load_courses_catalog(catalog_path)["PHYL00"]
    assert after_reject.official_name == "SINH LÝ HỌC"
    assert after_reject.credits == 4.0
    assert not (tmp_path / "data" / "NEWCLS" / "grades.db").exists()

    seen_accept: list[tuple[str, bool]] = []

    def _accept(prompt: str, *, default: bool = True, root_dir=None) -> bool:
        seen_accept.append((prompt, default))
        return True

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_confirm", side_effect=_accept),
    ):
        rc_accept = handle_import(class_key="NEWCLS", root_dir=tmp_path)

    assert rc_accept == 0
    assert seen_accept and seen_accept[0][1] is True
    after_accept = load_courses_catalog(catalog_path)["PHYL00"]
    assert after_accept.official_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert after_accept.display_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert after_accept.pass_threshold is None
    assert after_accept.output_alias != "Sinh lý"
    assert after_accept.last_used is not None
    # After 4a reset, Tier-2 relative prompt matched output_example 'Triết học' = 3.0.
    assert after_accept.credits == 3.0
    assert after_accept.output_alias == "Triết học"


def test_same_code_different_name_case_4a_with_unreadable_file_defaults_no(
    tmp_path: Path,
) -> None:
    """When another class has an unreadable input file, case 4a downgrades default to NO and non-TTY aborts."""
    _bootstrap_rules(tmp_path)
    catalog_path = tmp_path / "config" / "courses.toml"
    save_courses_catalog(
        catalog_path,
        {
            "PHYL00": CourseEntry(
                course_code="PHYL00",
                official_name="SINH LÝ HỌC",
                display_name="Sinh lý học",
                credits=4.0,
            )
        },
    )
    (tmp_path / "input" / "CLASS_B").mkdir(parents=True)
    (tmp_path / "input" / "CLASS_B" / "BAD.xlsx").write_bytes(b"corrupt")
    create_numeric_score_sheet(
        tmp_path / "input" / "NEWCLS" / "PHYL00.xlsx",
        course_title="TRIẾT HỌC MÁC - LÊ NIN",
        object_code="PHYL00.2627.NEWCLS",
    )

    seen_conflicts: list[CourseCodeConflict] = []

    def _capture(conflict: CourseCodeConflict) -> bool:
        seen_conflicts.append(conflict)
        return False

    sheet = parse_score_sheet(tmp_path / "input" / "NEWCLS" / "PHYL00.xlsx")
    with pytest.raises(UserCancelledError):
        sync_courses_catalog_from_sheets(
            catalog_path,
            [sheet],
            input_dir=tmp_path / "input",
            active_class_key="NEWCLS",
            conflict_resolver=_capture,
        )

    assert len(seen_conflicts) == 1
    assert seen_conflicts[0].default_confirm is False
    assert seen_conflicts[0].unreadable_files == (("CLASS_B", "BAD.xlsx"),)

    # Non-TTY follows default (NO) -> aborts without writing catalog or DB.
    with patch("gradeflow.cli.sys.stdin.isatty", return_value=False):
        rc = handle_import(class_key="NEWCLS", root_dir=tmp_path)
    assert rc == 0
    assert load_courses_catalog(catalog_path)["PHYL00"].official_name == "SINH LÝ HỌC"
    assert not (tmp_path / "data" / "NEWCLS" / "grades.db").exists()


def test_same_code_different_name_case_4b_other_class_in_use_defaults_no(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Case 4b lists affected classes, defaults to NO, aborts on non-TTY, and preserves other classes' DB on YES."""
    _bootstrap_rules(tmp_path)
    catalog_path = tmp_path / "config" / "courses.toml"
    save_courses_catalog(
        catalog_path,
        {
            "PHYL00": CourseEntry(
                course_code="PHYL00",
                official_name="SINH LÝ HỌC",
                display_name="Sinh lý học",
                credits=4.0,
                pass_threshold=5.0,
                output_alias="Sinh lý",
            )
        },
    )
    create_numeric_score_sheet(
        tmp_path / "input" / "PHCNK3" / "PHYL00.xlsx",
        course_title="SINH LÝ HỌC",
        object_code="PHYL00.2627.PHCNK3",
    )
    assert handle_import(class_key="PHCNK3", root_dir=tmp_path) == 0

    create_numeric_score_sheet(
        tmp_path / "input" / "NEWCLS" / "PHYL00.xlsx",
        course_title="TRIẾT HỌC MÁC - LÊ NIN",
        object_code="PHYL00.2627.NEWCLS",
    )

    with patch("gradeflow.cli.sys.stdin.isatty", return_value=False):
        rc_nontty = handle_import(class_key="NEWCLS", root_dir=tmp_path)
    assert rc_nontty == 0
    assert load_courses_catalog(catalog_path)["PHYL00"].official_name == "SINH LÝ HỌC"
    assert not (tmp_path / "data" / "NEWCLS" / "grades.db").exists()

    seen_defaults: list[bool] = []

    def _accept(prompt: str, *, default: bool = True, root_dir=None) -> bool:
        seen_defaults.append(default)
        assert "PHCNK3" in prompt
        return True

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_confirm", side_effect=_accept),
    ):
        rc_yes = handle_import(class_key="NEWCLS", root_dir=tmp_path)

    assert rc_yes == 0
    assert seen_defaults == [False]
    captured = capsys.readouterr()
    assert "PHCNK3" in captured.out
    updated = load_courses_catalog(catalog_path)["PHYL00"]
    assert updated.official_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert updated.credits is None
    assert updated.output_alias is None
    assert updated.pass_threshold is None

    # Other class's SQLite DB must stay untouched.
    conn = connect_database(tmp_path / "data" / "PHCNK3" / "grades.db")
    try:
        initialize_schema(conn)
        phcn_courses = list_courses(conn)
        assert phcn_courses["PHYL00"]["official_name"] == "SINH LÝ HỌC"
        assert phcn_courses["PHYL00"]["credits"] == 4.0
    finally:
        conn.close()


def test_same_code_same_normalized_name_skips_prompt_and_updates_last_used(
    tmp_path: Path,
) -> None:
    """Matching normalized official_name skips conflict prompt, preserves metadata, and updates last_used."""
    catalog_path = tmp_path / "courses.toml"
    save_courses_catalog(
        catalog_path,
        {
            "PHYL00": CourseEntry(
                course_code="PHYL00",
                official_name="TRIẾT HỌC MÁC - LÊ NIN",
                display_name="Triết học",
                aliases=["Triết học"],
                credits=3.0,
                output_alias="Triết học",
                pass_threshold=4.0,
                last_used=None,
            )
        },
    )
    sheet = parse_score_sheet(
        create_numeric_score_sheet(
            tmp_path / "PHYL00.xlsx",
            course_title="  triết học mác - lê nin  ",
            object_code="PHYL00.2627.NEWCLS",
        )
    )
    called = False

    def _should_not_run(_conflict: CourseCodeConflict) -> bool:
        nonlocal called
        called = True
        return False

    updated, _ = sync_courses_catalog_from_sheets(
        catalog_path,
        [sheet],
        conflict_resolver=_should_not_run,
        now_iso="2026-12-30T03:00:00Z",
    )
    assert called is False
    assert updated["PHYL00"].credits == 3.0
    assert updated["PHYL00"].output_alias == "Triết học"
    assert updated["PHYL00"].last_used == "2026-12-30T03:00:00Z"


def test_last_used_roundtrip_and_omitted_when_none(tmp_path: Path) -> None:
    """last_used is omitted from TOML when None and round-trips accurately when set."""
    catalog_path = tmp_path / "courses.toml"
    save_courses_catalog(
        catalog_path,
        {
            "A01": CourseEntry("A01", "MON A", "MON A", last_used=None),
            "B02": CourseEntry("B02", "MON B", "MON B", last_used="2026-12-30T02:58:00Z"),
        },
    )
    raw_text = catalog_path.read_text(encoding="utf-8")
    assert raw_text.count("last_used") == 1
    reloaded = load_courses_catalog(catalog_path)
    assert reloaded["A01"].last_used is None
    assert reloaded["B02"].last_used == "2026-12-30T02:58:00Z"


def test_sync_courses_never_mutates_any_class_toml(tmp_path: Path) -> None:
    """sync_courses_catalog_from_sheets never modifies any config/classes/*.toml (no placeholder promotion)."""
    catalog_path = tmp_path / "courses.toml"
    classes_dir = tmp_path / "classes"
    save_courses_catalog(catalog_path, {})
    save_class_config(
        classes_dir / "CLASS_A.toml",
        ClassConfig(
            class_key="CLASS_A",
            hk1=["Ngoại ngữ 1"],
            credit_overrides={"Ngoại ngữ 1": 3.0},
        ),
    )
    save_class_config(
        classes_dir / "CLASS_B.toml",
        ClassConfig(
            class_key="CLASS_B",
            hk1=["Ngoại ngữ 1"],
            credit_overrides={"Ngoại ngữ 1": 3.0},
        ),
    )
    before_a = (classes_dir / "CLASS_A.toml").read_text(encoding="utf-8")
    before_b = (classes_dir / "CLASS_B.toml").read_text(encoding="utf-8")

    sheet = parse_score_sheet(
        create_numeric_score_sheet(
            tmp_path / "LANG01.xlsx",
            course_title="NGOẠI NGỮ 1",
            object_code="LANG01.2627.CLASS_A",
        )
    )
    sync_courses_catalog_from_sheets(catalog_path, [sheet], classes_dir=classes_dir)
    assert (classes_dir / "CLASS_A.toml").read_text(encoding="utf-8") == before_a
    assert (classes_dir / "CLASS_B.toml").read_text(encoding="utf-8") == before_b
