"""Tests for compact reverse fzf layout and one-command A-Z 'all' workflow."""

from pathlib import Path
import subprocess
from unittest.mock import patch

from gradeflow.cli import main
from gradeflow.tui_fzf import fzf_select_multi, fzf_select_one


def test_fzf_uses_compact_reverse_layout() -> None:
    """fzf pickers render top-down (--layout=reverse) with compact height."""
    captured_cmds: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        captured_cmds.append(list(cmd))
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="item1\n", stderr="")

    with patch("gradeflow.tui_fzf.resolve_binary_path", return_value=Path("/usr/bin/fzf")):
        with patch("gradeflow.tui_fzf.subprocess.run", side_effect=fake_run):
            assert fzf_select_one(["item1", "item2"], prompt="> ") == "item1"
            assert fzf_select_multi(["item1", "item2"], prompt="> ") == ["item1"]

    for cmd in captured_cmds:
        assert "--layout=reverse" in cmd
        assert any(arg.startswith("--height=~") or arg == "--height=40%" for arg in cmd)


def test_all_subcommand_runs_full_pipeline(tmp_path: Path) -> None:
    """'gradeflow all XNTHK3 --mode formula' executes import -> extract -> check -> export."""
    call_order: list[str] = []

    def record(name: str, ret=0):
        def _inner(**_kwargs):
            call_order.append(name)
            return ret
        return _inner

    with (
        patch("gradeflow.cli.handle_import", side_effect=record("import", 0)),
        patch("gradeflow.cli.handle_extract_example", side_effect=record("extract", 0)),
        patch("gradeflow.cli.handle_check", side_effect=record("check", 0)),
        patch("gradeflow.cli.handle_export", side_effect=record("export", tmp_path / "out.xlsx")),
    ):
        code = main(["all", "XNTHK3", "--mode", "formula"])

    assert code == 0
    assert call_order == ["import", "extract", "check", "export"]
