"""Failed-first tests for Module 025: reusable notice box wrapper, positive-int credits retry loop, and numeric-switch prompt."""

from __future__ import annotations

from pathlib import Path
import unicodedata
from unittest.mock import patch

import pytest

from gradeflow.cli import (
    _parse_credits_arg,
    _prompt_missing_credits_interactive,
    handle_courses,
)
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    load_courses_catalog,
    save_class_config,
    save_courses_catalog,
)
from gradeflow.errors import UserCancelledError
from gradeflow.tui_fzf import format_notice_box

REPO_ROOT = Path(__file__).resolve().parent.parent


def _setup_workspace(tmp_path: Path, courses: dict[str, CourseEntry]) -> Path:
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(tmp_path / "config" / "courses.toml", courses)
    save_class_config(
        tmp_path / "config" / "classes" / "PHCNK3.toml",
        ClassConfig(
            class_key="PHCNK3",
            hk1=list(courses.keys()),
            hk2=[],
            input_courses=list(courses.keys()),
        ),
    )
    return tmp_path


def test_format_notice_box_aligns_vietnamese_nfd_and_supports_title_and_color() -> None:
    """format_notice_box aligns right borders accurately for NFC/NFD Vietnamese, supports title divider and ANSI color."""
    nfd_line = unicodedata.normalize("NFD", "Áp dụng chung cho tất cả các lớp học phần")
    plain = format_notice_box(
        [nfd_line, "Dòng ngắn"],
        title="CẢNH BÁO TOÀN CỤC",
        use_color=False,
    )
    lines = plain.splitlines()
    assert lines[0].startswith("╔") and lines[0].endswith("╗")
    assert lines[2].startswith("╠") and lines[2].endswith("╣")
    assert lines[-1].startswith("╚") and lines[-1].endswith("╝")
    # Every box line has identical normalized display length.
    lengths = {len(unicodedata.normalize("NFC", ln)) for ln in lines}
    assert len(lengths) == 1
    assert "\033[" not in plain

    colored = format_notice_box(["Nội dung"], title="TIÊU ĐỀ", use_color=True)
    assert colored.startswith("\033[1;33m")
    assert colored.endswith("\033[0m")


def test_parse_credits_arg_accepts_only_positive_integers() -> None:
    """_parse_credits_arg accepts only positive integers (1, 2, 3...) and rejects 0, negative, decimals, and non-numbers."""
    assert _parse_credits_arg("1") == (True, 1.0)
    assert _parse_credits_arg("  3  ") == (True, 3.0)
    assert _parse_credits_arg("12") == (True, 12.0)

    for bad in ("", "   ", "0", "-1", "-5", "2.5", "2,5", "2.0", "1,0", "+2", "abc"):
        ok, val = _parse_credits_arg(bad)
        assert ok is False and val is None, f"Expected '{bad}' to be rejected"


def test_switch_pass_fail_to_numeric_without_credits_prompts_with_retry_and_saves(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Switching pass_fail (credits=None) -> numeric prompts gum_input with global notice box and retries invalid values."""
    ws = _setup_workspace(
        tmp_path,
        {
            "MILI01": CourseEntry(
                "MILI01",
                "GIÁO DỤC QUỐC PHÒNG 1",
                "GDQP 1",
                credits=None,
                score_type="pass_fail",
                is_gpa_counted=False,
            )
        },
    )

    fzf_choices = iter([
        "MILI01\t",
        "score_type\t",
        "numeric\t",
        "back\t",
        "back\t",
    ])
    gum_answers = iter(["abc", "2.5", "0", "3"])
    gum_calls: list[str] = []

    def fake_gum_input(prompt: str, **_kw) -> str:
        gum_calls.append(prompt)
        return next(gum_answers)

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(fzf_choices)),
        patch("gradeflow.cli.gum_input", side_effect=fake_gum_input),
    ):
        rc = handle_courses(class_key="PHCNK3", root_dir=ws)

    assert rc == 0
    assert len(gum_calls) == 4  # retried 3 invalid inputs until "3" succeeded
    captured = capsys.readouterr()
    assert "╔" in captured.out and "TẤT CẢ CÁC LỚP" in captured.out
    assert "số nguyên dương" in captured.err.lower()

    reloaded = load_courses_catalog(ws / "config" / "courses.toml")
    assert reloaded["MILI01"].score_type == "numeric"
    assert reloaded["MILI01"].is_gpa_counted is True
    assert reloaded["MILI01"].credits == 3.0


def test_switch_pass_fail_to_numeric_esc_keeps_numeric_and_warns_export_reprompt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pressing Esc when prompted for credits after pass_fail -> numeric keeps numeric with credits=None and warns clearly."""
    ws = _setup_workspace(
        tmp_path,
        {
            "MILI01": CourseEntry(
                "MILI01",
                "GIÁO DỤC QUỐC PHÒNG 1",
                "GDQP 1",
                credits=None,
                score_type="pass_fail",
                is_gpa_counted=False,
            )
        },
    )

    fzf_choices = iter([
        "MILI01\t",
        "score_type\t",
        "numeric\t",
        "back\t",
        "back\t",
    ])

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(fzf_choices)),
        patch("gradeflow.cli.gum_input", side_effect=UserCancelledError()),
    ):
        rc = handle_courses(class_key="PHCNK3", root_dir=ws)

    assert rc == 0
    reloaded = load_courses_catalog(ws / "config" / "courses.toml")
    assert reloaded["MILI01"].score_type == "numeric"
    assert reloaded["MILI01"].credits is None

    out = capsys.readouterr().out
    assert "chưa có Số ĐVHT" in out or "chưa có ĐVHT" in out
    assert "xuất" in out.lower()


def test_menu6_credits_and_export_missing_credits_both_retry_invalid_and_show_global_box(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both Menu 6 credits edit and _prompt_missing_credits_interactive show global notice box and retry until valid integer."""
    ws = _setup_workspace(
        tmp_path,
        {
            "LANG01": CourseEntry("LANG01", "NGOẠI NGỮ 1", "Ngoại ngữ 1", credits=None),
        },
    )

    # 1) Menu 6 -> credits: invalid "1.5", "-2", then valid "4"
    fzf_choices = iter(["LANG01\t", "credits\t", "back\t", "back\t"])
    menu_inputs = iter(["1.5", "-2", "4"])
    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(fzf_choices)),
        patch("gradeflow.cli.gum_input", side_effect=lambda *_a, **_kw: next(menu_inputs)),
    ):
        assert handle_courses(class_key="PHCNK3", root_dir=ws) == 0

    menu_cap = capsys.readouterr()
    assert "╔" in menu_cap.out and "TẤT CẢ CÁC LỚP" in menu_cap.out
    assert load_courses_catalog(ws / "config" / "courses.toml")["LANG01"].credits == 4.0

    # 2) _prompt_missing_credits_interactive: invalid "2,5", "0", then valid "2"
    catalog = {"LANG01": CourseEntry("LANG01", "NGOẠI NGỮ 1", "Ngoại ngữ 1", credits=None)}
    save_courses_catalog(ws / "config" / "courses.toml", catalog)
    export_inputs = iter(["2,5", "0", "2"])
    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_choose", return_value="Nhập Số ĐVHT ngay"),
        patch("gradeflow.cli.gum_input", side_effect=lambda *_a, **_kw: next(export_inputs)),
    ):
        _prompt_missing_credits_interactive(
            ws, ws / "config" / "courses.toml", "PHCNK3", ["LANG01"], catalog
        )

    export_cap = capsys.readouterr()
    assert "╔" in export_cap.out and "TẤT CẢ CÁC LỚP" in export_cap.out
    assert catalog["LANG01"].credits == 2.0


def test_menu6_score_type_and_output_alias_show_global_notice_box(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Editing score_type or output_alias in Menu 6 prints the global notice box before modifying courses.toml."""
    ws = _setup_workspace(
        tmp_path,
        {
            "LANG01": CourseEntry("LANG01", "NGOẠI NGỮ 1", "Ngoại ngữ 1", credits=3.0),
        },
    )
    fzf_choices = iter(["LANG01\t", "output_alias\t", "back\t", "back\t"])
    before_alias_input: list[str] = []

    def fake_input(*_a, **_kw) -> str:
        before_alias_input.append(capsys.readouterr().out)
        return "Ngoại ngữ I"

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(fzf_choices)),
        patch("gradeflow.cli.gum_input", side_effect=fake_input),
    ):
        assert handle_courses(class_key="PHCNK3", root_dir=ws) == 0

    assert len(before_alias_input) == 1
    assert "╔" in before_alias_input[0] and "TẤT CẢ CÁC LỚP" in before_alias_input[0]
