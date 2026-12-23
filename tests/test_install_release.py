"""Failed-first tests for gradeflow.sh, install.sh, and scripts/release.sh."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_fake_bin(bin_dir: Path, name: str, script_body: str) -> Path:
    """Create an executable stub script inside bin_dir."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / name
    path.write_text(f"#!/usr/bin/env bash\nset -euo pipefail\n{script_body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_gradeflow_launcher_runs_uv_in_repo_root(tmp_path: Path) -> None:
    """Symlinked gradeflow.sh resolves its real target and calls 'uv run gradeflow' from GradeFlow/."""
    launcher = REPO_ROOT / "gradeflow.sh"
    assert launcher.is_file(), "gradeflow.sh must exist at GradeFlow root"

    fake_bin = tmp_path / "bin"
    log_file = tmp_path / "uv.log"
    _write_fake_bin(fake_bin, "uv", f'printf "%s|%s\\n" "$PWD" "$*" >> "{log_file}"')

    symlink_path = fake_bin / "gradeflow"
    symlink_path.symlink_to(launcher)

    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    result = subprocess.run([str(symlink_path)], cwd=tmp_path, env=env, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    logged = log_file.read_text(encoding="utf-8").strip()
    assert logged == f"{REPO_ROOT}|run gradeflow"


def test_install_sh_syncs_fetches_and_symlinks_then_uninstalls(tmp_path: Path) -> None:
    """install.sh runs uv sync, fetch_vendor.py, symlinks ~/.local/bin/gradeflow, and supports --uninstall."""
    install_script = REPO_ROOT / "install.sh"
    fake_home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    log_file = tmp_path / "calls.log"
    _write_fake_bin(fake_bin, "uv", f'printf "uv %s\\n" "$*" >> "{log_file}"')
    _write_fake_bin(fake_bin, "python3", f'printf "python3 %s\\n" "$*" >> "{log_file}"')

    env = dict(os.environ)
    env["HOME"] = str(fake_home)
    env["PATH"] = f"{fake_bin}:{env['PATH']}"

    install_res = subprocess.run(["bash", str(install_script)], env=env, capture_output=True, text=True)
    assert install_res.returncode == 0, install_res.stderr

    symlink = fake_home / ".local" / "bin" / "gradeflow"
    assert symlink.is_symlink()
    assert symlink.resolve() == (REPO_ROOT / "gradeflow.sh").resolve()

    calls = log_file.read_text(encoding="utf-8")
    assert "uv sync" in calls
    assert "fetch_vendor.py" in calls

    uninstall_res = subprocess.run(
        ["bash", str(install_script), "--uninstall"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert uninstall_res.returncode == 0, uninstall_res.stderr
    assert not symlink.exists() and not symlink.is_symlink()


def test_release_sh_rejects_invalid_or_missing_tag(tmp_path: Path) -> None:
    """scripts/release.sh exits non-zero in Vietnamese for empty or non-vX.Y.Z tags."""
    release_script = REPO_ROOT / "scripts" / "release.sh"
    assert release_script.is_file(), "scripts/release.sh must exist"

    for bad_tag in ("", "1.0.0", "v1.0", "release-1"):
        res = subprocess.run(["bash", str(release_script), bad_tag], cwd=tmp_path, capture_output=True, text=True)
        assert res.returncode != 0
        assert "tag" in res.stderr.lower() or "vX.Y.Z" in res.stderr


def _make_isolated_release_repo(tmp_path: Path, version: str = "0.1.0") -> Path:
    """Copy scripts/release.sh into an isolated tmp_path repo so tests never touch real files."""
    fake_repo = tmp_path / "repo"
    (fake_repo / "scripts").mkdir(parents=True, exist_ok=True)
    release_copy = fake_repo / "scripts" / "release.sh"
    release_copy.write_text((REPO_ROOT / "scripts" / "release.sh").read_text(encoding="utf-8"), encoding="utf-8")
    release_copy.chmod(0o755)
    (fake_repo / "pyproject.toml").write_text(
        f'[project]\nname = "gradeflow"\nversion = "{version}"\n',
        encoding="utf-8",
    )
    return release_copy


def test_release_sh_rejects_dirty_tree_and_existing_tag_and_test_failure(tmp_path: Path) -> None:
    """scripts/release.sh aborts safely when tree is dirty, tag exists, or make test fails."""
    release_script = _make_isolated_release_repo(tmp_path, version="1.0.0")
    fake_bin = tmp_path / "bin"
    _write_fake_bin(fake_bin, "uv", "exit 0")

    # 1. Dirty tree
    _write_fake_bin(
        fake_bin,
        "git",
        'if [ "$1" = "status" ]; then echo " M dirty.py"; exit 0; fi; exit 0',
    )
    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res_dirty = subprocess.run(["bash", str(release_script), "v1.0.0"], env=env, capture_output=True, text=True)
    assert res_dirty.returncode != 0

    # 2. Existing tag
    _write_fake_bin(
        fake_bin,
        "git",
        'if [ "$1" = "status" ]; then exit 0; fi\nif [ "$1" = "rev-parse" ]; then exit 0; fi\nexit 0',
    )
    res_exists = subprocess.run(["bash", str(release_script), "v1.0.0"], env=env, capture_output=True, text=True)
    assert res_exists.returncode != 0

    # 3. Failing make test
    _write_fake_bin(
        fake_bin,
        "git",
        'if [ "$1" = "status" ]; then exit 0; fi\nif [ "$1" = "rev-parse" ]; then exit 1; fi\nexit 0',
    )
    _write_fake_bin(fake_bin, "make", "exit 1")
    res_test_fail = subprocess.run(["bash", str(release_script), "v1.0.0"], env=env, capture_output=True, text=True)
    assert res_test_fail.returncode != 0


def test_release_sh_happy_path_tags_and_pushes(tmp_path: Path) -> None:
    """When clean, new tag, and tests pass, release.sh creates annotated tag and pushes it."""
    tag = "v0.1.0"
    release_script = _make_isolated_release_repo(tmp_path, version="0.1.0")
    fake_bin = tmp_path / "bin"
    log_file = tmp_path / "release.log"

    _write_fake_bin(fake_bin, "uv", "exit 0")
    _write_fake_bin(
        fake_bin,
        "git",
        f'''if [ "$1" = "status" ]; then exit 0; fi
if [ "$1" = "rev-parse" ]; then exit 1; fi
printf "git %s\\n" "$*" >> "{log_file}"''',
    )
    _write_fake_bin(fake_bin, "make", f'printf "make %s\\n" "$*" >> "{log_file}"')

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res = subprocess.run(["bash", str(release_script), tag], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr

    logged = log_file.read_text(encoding="utf-8")
    assert "make test" in logged
    assert f"git tag -a {tag} -m Release {tag}" in logged
    assert f"git push origin {tag}" in logged
