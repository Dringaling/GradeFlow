"""Failed-first tests for GradeFlow configuration loading and validation."""

from pathlib import Path

import pytest

from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    load_class_config,
    load_courses_catalog,
    load_rules_config,
    resolve_db_path,
    save_class_config,
    save_courses_catalog,
)
from gradeflow.errors import (
    CliDependencyError,
    ConfigError,
    DatabaseError,
    ExportError,
    GradeFlowError,
    ImportError_,
    ParserError,
    UserCancelledError,
)


VALID_RULES_TOML = """
[paths]
input_dir = "input"
output_dir = "output"
db_path = "data/{class_key}/grades.db"
template_path = "templates/output_template.xlsx"
courses_catalog = "config/courses.toml"
classes_dir = "config/classes"

[parsing]
decimal_input_separators = [",", "."]
special_codes = ["K", "VT", "CT"]
pass_values = ["Đ", "DAT", "Đạt", "P"]
fail_values = ["KĐ", "KDAT", "Không đạt", "F"]
verify_component_formula = true
round_mode = "ROUND_HALF_UP"
score_decimals = 1

[output_example]
enabled = true
subdir_name = "output_example"
credit_label_regex = "(?i)(đvht|đvhp|tín\\\\s*chỉ)"
auto_update_courses_aliases = true

[history_column]
mode = "all_attempts"
separator = "; "
decimal_separator = "."
show_when_single_attempt = false
special_display = "keep_code"
sort_by = ["exam_date", "attempt_no"]

[gpa]
pass_threshold = 4.0
round_gpa_decimals = 1
ungraded_policy = "treat_as_zero"
special_k_policy = "zero_in_gpa"

[output]
value_mode = "values"
recalc_with_libreoffice = true
filename_pattern = "{class_key}_{date}_{count:02d}.xlsx"
sheet_name_pattern = "{class_key}"
include_audit_sheet = true
sort_students_by = ["group_no", "full_name", "student_id"]
"""


def test_load_valid_rules_config(tmp_path: Path) -> None:
    """Valid rules.toml populates typed sections accurately."""
    rules_path = tmp_path / "rules.toml"
    rules_path.write_text(VALID_RULES_TOML, encoding="utf-8")

    rules = load_rules_config(rules_path)
    assert rules.paths.db_path == "data/{class_key}/grades.db"
    assert rules.gpa.ungraded_policy == "treat_as_zero"
    assert rules.output.filename_pattern == "{class_key}_{date}_{count:02d}.xlsx"
    assert rules.output.sort_students_by == ["group_no", "full_name", "student_id"]


def test_toml_syntax_error_reports_path_and_line_in_vietnamese(tmp_path: Path) -> None:
    """Malformed TOML raises ConfigError mentioning file path and line number."""
    bad_path = tmp_path / "broken.toml"
    bad_path.write_text("[paths]\ninput_dir = [unclosed\n", encoding="utf-8")

    with pytest.raises(ConfigError) as exc_info:
        load_rules_config(bad_path)

    message = str(exc_info.value)
    assert str(bad_path) in message
    assert "dòng" in message


def test_double_brace_placeholder_rejected(tmp_path: Path) -> None:
    """Double curly braces like {{class_key}} are rejected with ConfigError."""
    bad_rules = VALID_RULES_TOML.replace(
        'db_path = "data/{class_key}/grades.db"',
        'db_path = "data/{{class_key}}/grades.db"',
    )
    rules_path = tmp_path / "rules.toml"
    rules_path.write_text(bad_rules, encoding="utf-8")

    with pytest.raises(ConfigError) as exc_info:
        load_rules_config(rules_path)

    assert "ngoặc nhọn kép" in str(exc_info.value)


def test_courses_catalog_round_trip(tmp_path: Path) -> None:
    """Courses catalog saves and reloads aliases and metadata cleanly."""
    catalog_path = tmp_path / "courses.toml"
    initial = {
        "GENB03": CourseEntry(
            course_code="GENB03",
            official_name="SINH HỌC VÀ DI TRUYỀN",
            display_name="Sinh học & Di truyền",
            aliases=["Sinh học và di truyền"],
            credits=3.0,
            score_type="numeric",
            is_gpa_counted=True,
        ),
        "GDTC12": CourseEntry(
            course_code="GDTC12",
            official_name="GIÁO DỤC THỂ CHẤT I,II",
            display_name="GDTC I,II",
            aliases=["GDTC"],
            credits=None,
            score_type="pass_fail",
            is_gpa_counted=False,
        ),
    }
    save_courses_catalog(catalog_path, initial)
    loaded = load_courses_catalog(catalog_path)
    assert loaded["GENB03"].credits == 3.0
    assert loaded["GENB03"].is_gpa_counted is True
    assert loaded["GDTC12"].score_type == "pass_fail"
    assert loaded["GDTC12"].is_gpa_counted is False

    loaded["GENB03"].aliases.append("Sinh học va di truyen")
    save_courses_catalog(catalog_path, loaded)
    reloaded = load_courses_catalog(catalog_path)
    assert "Sinh học va di truyen" in reloaded["GENB03"].aliases


def test_class_config_round_trip_and_missing_key(tmp_path: Path) -> None:
    """Class config saves/loads curriculum and rejects missing class_key."""
    class_path = tmp_path / "XNTHK3.toml"
    cfg = ClassConfig(
        class_key="XNTHK3",
        display_title="Bảng điểm năm 1",
        cohort_label="Khóa 2026 - 2030",
        filter_by_roster=False,
        output_filename="",
        hk1_header="TBC HK1",
        hk2_header="TBC HK2",
        year_header="Cả năm",
        hk1=["GENB03"],
        hk2=["PHYL00"],
        no_gpa=["GDTC12"],
        credit_overrides={"GENB03": 2.0},
    )
    save_class_config(class_path, cfg)
    loaded = load_class_config(class_path)
    assert loaded.class_key == "XNTHK3"
    assert loaded.hk1 == ["GENB03"]
    assert loaded.credit_overrides == {"GENB03": 2.0}

    missing_key_path = tmp_path / "bad_class.toml"
    missing_key_path.write_text("[meta]\ndisplay_title = 'Test'\n", encoding="utf-8")
    with pytest.raises(ConfigError) as exc_info:
        load_class_config(missing_key_path)
    assert "class_key" in str(exc_info.value)


def test_resolve_db_path_relative_to_root(tmp_path: Path) -> None:
    """resolve_db_path expands {class_key} relative to the GradeFlow root."""
    rules_path = tmp_path / "rules.toml"
    rules_path.write_text(VALID_RULES_TOML, encoding="utf-8")
    rules = load_rules_config(rules_path)

    resolved = resolve_db_path(rules, "XNTHK3", root_dir=tmp_path)
    assert resolved == tmp_path / "data" / "XNTHK3" / "grades.db"


def test_domain_errors_inherit_base_and_user_cancelled_has_vietnamese() -> None:
    """All domain exceptions inherit GradeFlowError and carry Vietnamese text."""
    for exc_cls in (
        ConfigError,
        DatabaseError,
        ParserError,
        ImportError_,
        ExportError,
        CliDependencyError,
        UserCancelledError,
    ):
        assert issubclass(exc_cls, GradeFlowError)
    assert "hủy" in str(UserCancelledError()).lower()
