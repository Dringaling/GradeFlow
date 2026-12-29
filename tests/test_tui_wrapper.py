"""Failed-first tests for the shared fzf/gum TUI wrapper (MIA16 palette)."""

from pathlib import Path
import subprocess
from unittest.mock import patch

import pytest

from gradeflow.errors import CliDependencyError, UserCancelledError
from gradeflow.tui_fzf import (
    build_themed_env,
    format_notice_box,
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


def test_build_themed_env_includes_mia16_colors() -> None:
    """Themed subprocess env injects full MIA16 palette for both gum and fzf."""
    env = build_themed_env({"PATH": "/usr/bin"})
    assert "FZF_DEFAULT_OPTS" in env
    opts = env["FZF_DEFAULT_OPTS"]
    for token in (
        "bg:#1b1f27",
        "bg+:#232934",
        "hl:#e9c786",
        "header:#b2ccd6",
        "header-bg:#232934",
        "border:#56729d",
        "separator:#4f4e4d",
        "label:#b2ccd6",
        "query:#efeeec",
        "gutter:#1b1f27",
        "pointer:#cb66b8",
        "marker:#cb66b8",
        "spinner:#cb66b8",
        "prompt:#66a5d2",
        "info:#9b9a98",
    ):
        assert token in opts, f"Missing fzf color token: {token}"

    assert env["GUM_INPUT_CURSOR_FOREGROUND"] == "#cb66b8"
    assert env["GUM_INPUT_PROMPT_FOREGROUND"] == "#66a5d2"
    assert env["GUM_INPUT_PLACEHOLDER_FOREGROUND"] == "#4f4e4d"
    assert env["GUM_CHOOSE_CURSOR_FOREGROUND"] == "#cb66b8"
    assert env["GUM_CHOOSE_SELECTED_FOREGROUND"] == "#e9c786"
    assert env["GUM_CHOOSE_HEADER_FOREGROUND"] == "#b2ccd6"
    assert env["GUM_CONFIRM_PROMPT_FOREGROUND"] == "#66a5d2"
    assert env["GUM_CONFIRM_SELECTED_BACKGROUND"] == "#42378a"
    assert env["GUM_CONFIRM_SELECTED_FOREGROUND"] == "#efeeec"
    assert env["GUM_SPIN_SPINNER_FOREGROUND"] == "#cb66b8"
    assert env["GUM_SPIN_TITLE_FOREGROUND"] == "#b2ccd6"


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


def test_fzf_main_and_sub_headers_and_3layer_keycaps(tmp_path: Path) -> None:
    """Main header uses ACCENT_BG banner, sub-header uses BG_SURFACE, and hints use 3-layer MIA16 keycaps."""
    from gradeflow.tui_fzf import (
        FZF_COLOR_SCHEME,
        MIA16_ACCENT_BG,
        MIA16_BG_SURFACE,
        MIA16_HEADER_SUB,
        MIA16_TEXT_PRIMARY,
        fzf_select_multi,
        style_fzf_header_main,
        style_fzf_header_sub,
        style_fzf_hint,
    )

    assert f"header:{MIA16_HEADER_SUB}" in FZF_COLOR_SCHEME
    assert f"header-bg:{MIA16_BG_SURFACE}" in FZF_COLOR_SCHEME
    assert MIA16_ACCENT_BG == "#42378a"
    assert MIA16_TEXT_PRIMARY == "#efeeec"

    # Main header: ACCENT_BG (66;55;138) + bold TEXT_PRIMARY (239;238;236)
    styled_main = style_fzf_header_main("Chọn thao tác GradeFlow:")
    assert "48;2;66;55;138" in styled_main
    assert "38;2;239;238;236" in styled_main
    assert "Chọn thao tác GradeFlow:" in styled_main

    # Sub-header: BG_SURFACE (35;41;52) + HEADER_SUB (178;204;214)
    styled_sub = style_fzf_header_sub("Danh sách môn học")
    assert "48;2;35;41;52" in styled_sub
    assert "38;2;178;204;214" in styled_sub
    assert "Danh sách môn học" in styled_sub

    # 3 keys -> strong keycap: KEY_WARN bg (233;199;134) + bold BG_BASE fg (27;31;39) on lifted HINT_BG (47;56;72)
    styled_strong = style_fzf_hint("↑/↓: chọn lệnh • Enter: thực hiện • Esc: quay lại")
    assert "48;2;47;56;72" in styled_strong
    assert "38;2;27;31;39" in styled_strong
    assert "48;2;233;199;134" in styled_strong
    assert "1;38;2;239;238;236mchọn lệnh" in styled_strong
    assert " ↑/↓ " in styled_strong
    assert " Enter " in styled_strong
    assert " Esc " in styled_strong

    # 4+ keys -> subtle keycap: ACCENT_BG bg (66;55;138) + bold KEY_WARN fg (233;199;134) without splitting Alt+↑/↓
    styled_subtle = style_fzf_hint("↑/↓: chọn lệnh • Enter: thực hiện • Alt+↑/↓: đọc mô tả • Esc: quay lại")
    assert "48;2;47;56;72" in styled_subtle
    assert "38;2;233;199;134" in styled_subtle
    assert "48;2;66;55;138" in styled_subtle
    assert "1;38;2;239;238;236mthực hiện" in styled_subtle
    assert " Alt+↑/↓ " in styled_subtle

    fake_res = subprocess.CompletedProcess(args=["fzf"], returncode=0, stdout="a\tItem\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        fzf_select_one(
            ["a\tItem"],
            header="Menu chính",
            header_level="main",
            preview_cmd="echo ok",
            root_dir=tmp_path,
        )
        cmd_one = mock_run.call_args[0][0]
        assert "--ansi" in cmd_one
        hdr_one = cmd_one[cmd_one.index("--header") + 1]
        assert "48;2;66;55;138" in hdr_one
        assert "38;2;239;238;236" in hdr_one
        assert " Alt+↑/↓ " in hdr_one
        assert "\n\n" in hdr_one  # blank line separating header and prominent hint bar
        assert hdr_one.splitlines()[-1] == " "  # non-strippable blank row separating hint bar and menu items

        fzf_select_multi(["a\tItem"], header="Chọn môn HK1", tall=True, root_dir=tmp_path)
        cmd_multi = mock_run.call_args[0][0]
        assert "--ansi" in cmd_multi
        hdr_multi = cmd_multi[cmd_multi.index("--header") + 1]
        assert "48;2;35;41;52" in hdr_multi
        assert "38;2;178;204;214" in hdr_multi
        assert " Tab " in hdr_multi


def test_format_notice_box_supports_mia16_tones_and_preserves_legacy_default() -> None:
    """format_notice_box supports MIA16 semantic tones while preserving legacy 1;33 when tone is omitted."""
    legacy = format_notice_box(["Nội dung"], title="TIÊU ĐỀ", use_color=True)
    assert legacy.startswith("\033[1;33m")
    assert legacy.endswith("\033[0m")

    warn = format_notice_box(["Cảnh báo"], title="WARN", tone="warn", use_color=True)
    assert "38;2;233;199;134" in warn
    assert warn.endswith("\033[0m")

    err = format_notice_box(["Lỗi"], title="ERROR", tone="error", use_color=True)
    assert "38;2;219;125;89" in err

    ok = format_notice_box(["Thành công"], title="OK", tone="success", use_color=True)
    assert "38;2;127;186;92" in ok

    info = format_notice_box(["Thông tin"], title="INFO", tone="info", use_color=True)
    assert "38;2;102;165;210" in info


def test_brand_gold_prompt_color_and_version_from_pyproject(tmp_path: Path) -> None:
    """Main menu reads version from pyproject.toml and overrides prompt color to MIA16_BRAND_GOLD."""
    from gradeflow.cli import _run_interactive_menu
    from gradeflow.config import read_app_version
    from gradeflow.tui_fzf import MIA16_BRAND_GOLD

    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "gradeflow"\nversion = "9.8.7"\n', encoding="utf-8")
    assert read_app_version(tmp_path) == "9.8.7"

    fake_res = subprocess.CompletedProcess(args=["fzf"], returncode=0, stdout="exit\tThoát\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        fzf_select_one(
            ["exit\tThoát"],
            prompt="GradeFlow v9.8.7 > ",
            root_dir=tmp_path,
        )
        cmd = mock_run.call_args[0][0]
        assert "--color" in cmd
        assert f"prompt:{MIA16_BRAND_GOLD}" in cmd

    rules_dst = tmp_path / "config" / "rules.toml"
    rules_dst.parent.mkdir(parents=True, exist_ok=True)
    repo_rules = Path(__file__).resolve().parent.parent / "config" / "rules.example.toml"
    rules_dst.write_text(repo_rules.read_text(encoding="utf-8"), encoding="utf-8")

    with patch("gradeflow.cli.fzf_select_one", return_value="exit\tThoát") as mock_picker:
        assert _run_interactive_menu(tmp_path) == 0
    assert mock_picker.call_args.kwargs["prompt"] == "GradeFlow v9.8.7 > "

