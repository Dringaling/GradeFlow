"""Failed-first tests for Bug #1 (gum_input/gum_choose stderr pipe) and fzf height/preview UX."""

from __future__ import annotations

import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import time
from unittest.mock import MagicMock, patch

import pytest

from gradeflow.tui_fzf import fzf_select_one, gum_choose, gum_input, resolve_binary_path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_gum_input_and_choose_do_not_pipe_stderr(tmp_path: Path) -> None:
    """gum_input and gum_choose must capture only stdout so gum can render TUI on stderr TTY."""
    fake_res = MagicMock(returncode=0, stdout="5.0\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "gum"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        assert gum_input("Nhập ngưỡng: ", placeholder="4.0", root_dir=tmp_path) == "5.0"
        input_kwargs = mock_run.call_args.kwargs
        assert input_kwargs.get("stdout") is subprocess.PIPE
        assert input_kwargs.get("capture_output") is not True
        assert input_kwargs.get("stderr") is None

        assert gum_choose(["A", "B"], header="Chọn", root_dir=tmp_path) == "5.0"
        choose_kwargs = mock_run.call_args.kwargs
        assert choose_kwargs.get("stdout") is subprocess.PIPE
        assert choose_kwargs.get("capture_output") is not True
        assert choose_kwargs.get("stderr") is None


@pytest.mark.skipif(sys.platform == "win32", reason="PTY test requires POSIX pty")
def test_gum_input_works_in_real_pty() -> None:
    """Real bundled gum v2 binary accepts input inside a PTY without panicking."""
    import fcntl
    import pty
    import termios

    try:
        resolve_binary_path("gum", root_dir=REPO_ROOT)
    except Exception:
        pytest.skip("Không có binary gum để chạy PTY test.")

    pid, fd = pty.fork()
    if pid == 0:
        try:
            val = gum_input("Ngưỡng Đạt 0-10 (trống = mặc định 4.0): ", root_dir=REPO_ROOT)
            os.write(1, f"RESULT={val}\n".encode("utf-8"))
            os._exit(0)
        except Exception as exc:
            os.write(1, f"ERROR={type(exc).__name__}:{exc}\n".encode("utf-8"))
            os._exit(1)

    winsize = struct.pack("HHHH", 30, 120, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
    time.sleep(0.35)
    os.write(fd, b"5.5\r")

    output = bytearray()
    deadline = time.time() + 4.0
    exit_status: int | None = None
    while time.time() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                output.extend(chunk)
            except OSError:
                break
        done_pid, status = os.waitpid(pid, os.WNOHANG)
        if done_pid:
            exit_status = status
            break

    if exit_status is None:
        try:
            os.kill(pid, 9)
        except OSError:
            pass
        _, exit_status = os.waitpid(pid, 0)
    os.close(fd)

    decoded = output.decode("utf-8", errors="replace")
    assert os.WIFEXITED(exit_status) and os.WEXITSTATUS(exit_status) == 0, f"gum_input failed: {decoded}"
    assert "RESULT=5.5" in decoded


def test_fzf_select_one_uses_tall_height_alt_preview_binds_and_header_hint(tmp_path: Path) -> None:
    """Preview-enabled fzf uses tall height (~85%, min-height=22), Alt+Up/Down binds, and header guide."""
    fake_res = MagicMock(returncode=0, stdout="opt\tLabel\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        fzf_select_one(["opt\tLabel"], header="Menu chính", preview_cmd="echo preview", root_dir=tmp_path)
        cmd_preview = mock_run.call_args[0][0]
        from gradeflow.tui_fzf import resolve_fzf_height
        assert f"--height={resolve_fzf_height(tmp_path)}" in cmd_preview
        assert "--min-height=22" in cmd_preview
        assert "--bind=alt-up:preview-up,alt-down:preview-down" in cmd_preview
        header_idx = cmd_preview.index("--header")
        header_text = cmd_preview[header_idx + 1]
        assert "Menu chính" in header_text
        assert "Alt+↑/↓" in header_text
        assert "Enter" in header_text

        fzf_select_one(["opt\tLabel"], header="Chọn lớp", root_dir=tmp_path)
        cmd_plain = mock_run.call_args[0][0]
        assert "--height=~14" in cmd_plain
        assert "--bind=alt-up:preview-up,alt-down:preview-down" not in cmd_plain
        plain_header = cmd_plain[cmd_plain.index("--header") + 1]
        assert "Chọn lớp" in plain_header
        assert "Enter" in plain_header
        assert "Alt+↑/↓" not in plain_header
