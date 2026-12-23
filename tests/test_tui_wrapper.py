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
