"""Failed-first tests for the shared fzf/gum TUI wrapper (SLS08 palette)."""

from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from gradeflow.errors import CliDependencyError, UserCancelledError
from gradeflow.tui_fzf import (
    build_themed_env,
    fzf_select_one,
    gum_confirm,
    resolve_binary_path,
)


def test_resolve_binary_prefers_vendor_over_path(tmp_path: Path) -> None:
    """Bundled vendor/<name>/<arch>/<name> binary takes priority over PATH."""
    vendor_bin = tmp_path / "vendor" / "fzf" / "x86_64" / "fzf"
    vendor_bin.parent.mkdir(parents=True)
    vendor_bin.write_bytes(b"bin")
    vendor_bin.chmod(0o755)

    with patch("gradeflow.tui_fzf.shutil.which", return_value="/usr/bin/fzf"):
        found = resolve_binary_path("fzf", root_dir=tmp_path)
    assert found == vendor_bin


def test_resolve_binary_missing_raises_vietnamese_error(tmp_path: Path) -> None:
    """Missing binary in both vendor/ and PATH raises CliDependencyError in Vietnamese."""
    with patch("gradeflow.tui_fzf.shutil.which", return_value=None):
        with pytest.raises(CliDependencyError) as exc_info:
            resolve_binary_path("gum", root_dir=tmp_path)
    assert "install.sh" in str(exc_info.value)


def test_build_themed_env_includes_sls08_colors() -> None:
    """Themed subprocess env injects SLS08 palette for both gum and fzf."""
    env = build_themed_env({"PATH": "/usr/bin"})
    assert "FZF_DEFAULT_OPTS" in env
    assert "#0d2b45" in env["FZF_DEFAULT_OPTS"]
    assert env["GUM_CONFIRM_SELECTED_BACKGROUND"] == "#d08159"
    assert env["GUM_CHOOSE_CURSOR_FOREGROUND"] == "#ffd4a3"


def test_fzf_cancel_raises_user_cancelled() -> None:
    """Exit code 130 from fzf (Esc/Ctrl-C) raises UserCancelledError cleanly and passes UTF-8 encoding."""
    completed = subprocess.CompletedProcess(args=["fzf"], returncode=130, stdout="", stderr="")
    with patch("gradeflow.tui_fzf.resolve_binary_path", return_value=Path("/usr/bin/fzf")):
        with patch("gradeflow.tui_fzf.subprocess.run", return_value=completed) as mock_run:
            with pytest.raises(UserCancelledError):
                fzf_select_one(["item1", "item2"], prompt="Chọn: ")
    assert mock_run.call_args.kwargs.get("encoding") == "utf-8"


def test_gum_confirm_returns_boolean() -> None:
    """gum_confirm maps returncode 0 -> True and 1 -> False."""
    with patch("gradeflow.tui_fzf.resolve_binary_path", return_value=Path("/usr/bin/gum")):
        with patch(
            "gradeflow.tui_fzf.subprocess.run",
            return_value=subprocess.CompletedProcess(args=["gum"], returncode=0),
        ):
            assert gum_confirm("Xác nhận?") is True
        with patch(
            "gradeflow.tui_fzf.subprocess.run",
            return_value=subprocess.CompletedProcess(args=["gum"], returncode=1),
        ):
            assert gum_confirm("Xác nhận?") is False


def test_fzf_header_and_command_keys_use_prominent_sls08_ansi_styling(tmp_path: Path) -> None:
    """fzf menus enable --ansi, use bright SLS08 header colors, and highlight shortcut keys in SLS08 keycaps."""
    from gradeflow.tui_fzf import (
        FZF_COLOR_SCHEME,
        SLS08_5,
        SLS08_6,
        fzf_select_multi,
        style_fzf_header_title,
        style_fzf_hint,
    )

    assert f"header:{SLS08_6}" in FZF_COLOR_SCHEME
    env = build_themed_env({"PATH": "/usr/bin"})
    assert env["GUM_CHOOSE_HEADER_FOREGROUND"] == SLS08_6

    # Main header title styled in bold SLS08_5 (#ffaa5e -> 255;170;94).
    styled_title = style_fzf_header_title("Chọn thao tác GradeFlow:")
    assert "38;2;255;170;94" in styled_title
    assert "Chọn thao tác GradeFlow:" in styled_title

    # Shortcut keys styled in SLS08_0 (#0d2b45 -> 13;43;69) on SLS08_6 (#ffd4a3 -> 255;212;163) without splitting Alt+↑/↓.
    styled_hint = style_fzf_hint("↑/↓: chọn lệnh • Enter: thực hiện • Alt+↑/↓: đọc mô tả • Esc: quay lại")
    assert "38;2;13;43;69;48;2;255;212;163m Alt+↑/↓ " in styled_hint
    assert "38;2;13;43;69;48;2;255;212;163m Enter " in styled_hint
    assert "38;2;13;43;69;48;2;255;212;163m Esc " in styled_hint
    assert SLS08_5 == "#ffaa5e"

    fake_res = subprocess.CompletedProcess(args=["fzf"], returncode=0, stdout="a\tItem\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        fzf_select_one(["a\tItem"], header="Menu chính", preview_cmd="echo ok", root_dir=tmp_path)
        cmd_one = mock_run.call_args[0][0]
        assert "--ansi" in cmd_one
        hdr_one = cmd_one[cmd_one.index("--header") + 1]
        assert "38;2;255;170;94" in hdr_one
        assert "48;2;255;212;163m Alt+↑/↓ " in hdr_one

        fzf_select_multi(["a\tItem"], header="Chọn môn HK1", tall=True, root_dir=tmp_path)
        cmd_multi = mock_run.call_args[0][0]
        assert "--ansi" in cmd_multi
        hdr_multi = cmd_multi[cmd_multi.index("--header") + 1]
        assert "38;2;255;170;94" in hdr_multi
        assert "48;2;255;212;163m Tab " in hdr_multi

