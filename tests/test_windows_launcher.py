"""Failed-first tests for Module 014: Windows bat/ps1 encoding, uv fallback, pause guarantees, and Windows CI."""

from __future__ import annotations

from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_windows_scripts_have_utf8_bom_and_crlf() -> None:
    """gradeflow.ps1 must have UTF-8 BOM + CRLF (for PowerShell 5.1); gradeflow.bat must have CRLF."""
    ps1_bytes = (REPO_ROOT / "scripts" / "gradeflow.ps1").read_bytes()
    bat_bytes = (REPO_ROOT / "gradeflow.bat").read_bytes()

    assert ps1_bytes.startswith(b"\xef\xbb\xbf"), "scripts/gradeflow.ps1 must start with UTF-8 BOM for PowerShell 5.1"
    assert b"\r\n" in ps1_bytes, "scripts/gradeflow.ps1 must use CRLF line endings"
    assert b"\n" not in ps1_bytes.replace(b"\r\n", b""), "scripts/gradeflow.ps1 must not contain bare LF"
    ps1_bytes[3:].decode("ascii")  # keep gradeflow.ps1 messages pure ASCII to avoid Windows console mojibake

    assert b"\r\n" in bat_bytes, "gradeflow.bat must use CRLF line endings"
    assert b"\n" not in bat_bytes.replace(b"\r\n", b""), "gradeflow.bat must not contain bare LF"
    bat_bytes.decode("ascii")  # gradeflow.bat must stay 100% pure ASCII for cmd.exe safety


def test_gradeflow_bat_avoids_block_errorlevel_bug_and_wt_detaching() -> None:
    """gradeflow.bat must not expand %ERRORLEVEL% inside parenthesized blocks and must not detach via wt.exe."""
    bat_text = (REPO_ROOT / "gradeflow.bat").read_text(encoding="utf-8")

    # Detect any %ERRORLEVEL% inside (...) blocks.
    paren_blocks = re.findall(r"\([^)]*\)", bat_text, flags=re.DOTALL)
    for block in paren_blocks:
        assert "%ERRORLEVEL%" not in block.upper(), f"Found unsafe %ERRORLEVEL% inside block: {block}"

    assert "wt.exe" not in bat_text.lower(), "gradeflow.bat must not detach into wt.exe without pause"
    assert "gradeflow.ps1" in bat_text
    assert "pause" in bat_text.lower()


def test_gradeflow_ps1_has_transcript_logging_steps_uv_fallback_and_safe_stderr() -> None:
    """gradeflow.ps1 logs to gradeflow-win.log, prints [1/6]..[6/6], supports -m uv fallback, and handles native stderr."""
    ps1_text = (REPO_ROOT / "scripts" / "gradeflow.ps1").read_text(encoding="utf-8-sig")

    assert "Start-Transcript" in ps1_text
    assert "gradeflow-win.log" in ps1_text
    assert "[1/6]" in ps1_text and "[6/6]" in ps1_text
    assert "-m" in ps1_text and "uv" in ps1_text
    assert 'ErrorActionPreference = "Continue"' in ps1_text or "ErrorActionPreference = 'Continue'" in ps1_text
    assert "[string[]]$allArgs = @()" in ps1_text, "Invoke-Native must avoid scalar string + array concatenation bug"
    assert "$script:LastNativeExitCode = $LASTEXITCODE" in ps1_text, "Invoke-Native must not mix stdout with return code"
    assert "= Invoke-Native" not in ps1_text, "Do not capture Invoke-Native output into a variable (breaks TTY & exit code)"
    assert "Read-Host" in ps1_text
    assert "finally" in ps1_text


def test_gitignore_excludes_windows_log() -> None:
    """gradeflow-win.log must be ignored by git."""
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "gradeflow-win.log" in gitignore


def test_release_workflow_runs_real_windows_smoke_test() -> None:
    """release.yml runs package-windows-x86_64 on windows-latest with PowerShell ParseFile and CLI smoke test."""
    workflow = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "windows-latest" in workflow
    assert "PYTHONUTF8" in workflow
    assert "ParseFile" in workflow
    assert "fzf.exe" in workflow
    assert "gum.exe" in workflow
    assert "uv run gradeflow --help" in workflow


def test_scripts_handle_cp1252_console_without_unicode_encode_error() -> None:
    """CLI scripts reconfigure stdout/stderr to UTF-8 so Vietnamese output never crashes under cp1252."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    for script in ("scripts/fetch_vendor.py", "scripts/package_release.py", "scripts/self_update.py"):
        res = subprocess.run(
            [sys.executable, str(REPO_ROOT / script), "--help"],
            env=env,
            capture_output=True,
        )
        assert res.returncode == 0, f"{script} crashed under cp1252: {res.stderr!r}"
