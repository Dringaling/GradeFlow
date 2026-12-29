"""Tests for Module 016: numbered fzf main menu and structured Vietnamese previews."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from gradeflow.cli import _run_interactive_menu
from gradeflow.messages import cli as cli_messages
from gradeflow.tui_fzf import fzf_select_one

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_main_menu_labels_are_numbered_with_all_first_and_exit_last() -> None:
    """Main menu keeps command keys before tab, puts [A-Z] all first, numbers 1-6, and leaves exit unnumbered."""
    assert cli_messages.MENU_ALL.startswith("all\t[A-Z] ")
    assert cli_messages.MENU_IMPORT.startswith("import\t1. ")
    assert cli_messages.MENU_EXTRACT.startswith("extract-example\t2. ")
    assert cli_messages.MENU_CHECK.startswith("check\t3. ")
    assert cli_messages.MENU_EXPORT.startswith("export\t4. ")
    assert cli_messages.MENU_POLICY_FMT.startswith("policy\t5. ")
    assert cli_messages.MENU_COURSES.startswith("courses\t6. ")
    assert cli_messages.MENU_CURRICULUM.startswith("curriculum\t7. ")
    assert cli_messages.MENU_EXIT == "exit\tThoát"


def test_all_previews_have_structured_vietnamese_content_and_synthetic_examples() -> None:
    """All previews (except exit/back) follow the 3-part format with mônA/MONA/sinh_viên_A/MSV_A examples."""
    assert cli_messages.MENU_PREVIEWS["exit"] == ""

    preview_groups = [
        ({k: v for k, v in cli_messages.MENU_PREVIEWS.items() if k != "exit"}, {"all", "import", "extract-example", "check", "export", "policy", "courses", "curriculum"}),
        (cli_messages.EXPORT_MODE_PREVIEWS, {"values", "formula"}),
        (cli_messages.POLICY_PREVIEWS, {"treat_as_zero", "exclude_from_denom", "exclude_class_ungraded"}),
        ({k: v for k, v in cli_messages.COURSES_DETAIL_PREVIEWS.items() if k != "back"}, {"score_type", "pass_threshold"}),
        ({k: v for k, v in cli_messages.COURSES_SCORE_TYPE_PREVIEWS.items() if k != "back"}, {"numeric", "pass_fail"}),
    ]
    synthetic_markers = ("mônA", "MONA", "sinh_viên_A", "MSV_A")

    for mapping, expected_keys in preview_groups:
        assert expected_keys.issubset(mapping.keys())
        for key in expected_keys:
            text = mapping[key]
            assert "Mục đích:" in text, f"Missing 'Mục đích:' in {key}"
            assert "Khi nào nên dùng:" in text, f"Missing 'Khi nào nên dùng:' in {key}"
            assert "Ví dụ:" in text, f"Missing 'Ví dụ:' in {key}"
            assert any(marker in text for marker in synthetic_markers), (
                f"Preview '{key}' must include synthetic example (mônA/MONA/sinh_viên_A/MSV_A)"
            )


def test_fzf_uses_wider_taller_layout_when_preview_enabled(tmp_path: Path) -> None:
    """fzf_select_one uses height=85%, min-height=22, and right:52%:wrap only when preview_cmd is provided."""
    fake_res = MagicMock(returncode=0, stdout="import\t1. Nạp\n")
    with patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"), patch(
        "gradeflow.tui_fzf.subprocess.run", return_value=fake_res
    ) as mock_run:
        fzf_select_one(["a"], root_dir=tmp_path)
        cmd_no_preview = mock_run.call_args[0][0]
        assert "--height=~14" in cmd_no_preview
        assert not any(arg.startswith("--preview-window=") for arg in cmd_no_preview)

        fzf_select_one(["a"], preview_cmd="echo ok", root_dir=tmp_path)
        cmd_with_preview = mock_run.call_args[0][0]
        from gradeflow.tui_fzf import resolve_fzf_height
        assert f"--height={resolve_fzf_height(tmp_path)}" in cmd_with_preview
        assert "--min-height=22" in cmd_with_preview
        assert "--preview-window=right:52%:wrap" in cmd_with_preview


def test_interactive_main_menu_and_export_mode_pass_preview_cmd(tmp_path: Path) -> None:
    """Main menu and export mode picker both pass preview_cmd pointing at their preview dicts."""
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "input" / "TEST1").mkdir(parents=True)
    (tmp_path / "input" / "TEST1" / "sheet.xlsx").write_bytes(b"xlsx")
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    seen_previews: list[str | None] = []
    answers = iter(["export\t", "TEST1", "values\t", "exit\t"])

    def fake_fzf(_items: list[str], **kwargs) -> str:
        seen_previews.append(kwargs.get("preview_cmd"))
        return next(answers)

    with patch("gradeflow.cli.fzf_select_one", side_effect=fake_fzf), patch(
        "gradeflow.cli.handle_export", return_value=tmp_path / "out.xlsx"
    ):
        rc = _run_interactive_menu(tmp_path)

    assert rc == 0
    assert len(seen_previews) == 4
    assert seen_previews[0] is not None and "MENU_PREVIEWS" in seen_previews[0]
    assert seen_previews[2] is not None and "EXPORT_MODE_PREVIEWS" in seen_previews[2]


def test_main_menu_rows_align_with_fixed_width_truncated_key_column(tmp_path: Path) -> None:
    """Long command keys like extract-example are truncated to fixed width so labels align vertically."""
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "input" / "TEST1").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    captured_items: list[str] = []

    def fake_fzf(items: list[str], **_kwargs) -> str:
        captured_items.extend(items)
        return "exit\t"

    with patch("gradeflow.cli.fzf_select_one", side_effect=fake_fzf):
        rc = _run_interactive_menu(tmp_path)

    assert rc == 0
    display_cols = [item.split("\t", 1)[1] for item in captured_items]
    # Every visible row puts its Vietnamese label starting at the exact same offset (10 + 2 = 12).
    for item, visible in zip(captured_items, display_cols, strict=True):
        raw_key = item.split("\t", 1)[0]
        assert len(visible[:10]) == 10, f"Unaligned key column for {raw_key}: {visible!r}"
        assert visible[10:12] == "  ", f"Missing 2-space separator for {raw_key}: {visible!r}"
        assert visible[12:].strip(), f"Empty label for {raw_key}: {visible!r}"
    # Full key is preserved before \t for parsing and preview lookup.
    assert any(item.startswith("extract-example\t") for item in captured_items)
    extract_visible = next(item.split("\t", 1)[1] for item in captured_items if item.startswith("extract-example\t"))
    assert extract_visible.startswith("extract-e…  2. ")
