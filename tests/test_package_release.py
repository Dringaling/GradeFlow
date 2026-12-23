"""Failed-first tests for Module 013: release packaging, gitkeep, and clean install smoke test."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import tarfile

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_package_module():
    script_path = REPO_ROOT / "scripts" / "package_release.py"
    assert script_path.is_file(), "scripts/package_release.py must exist"
    spec = importlib.util.spec_from_file_location("package_release", script_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_exe(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _create_fake_release_repo(root: Path, *, include_bins: bool = True, dirty_git_token: bool = False) -> Path:
    """Create a realistic GradeFlow repo layout inside tmp_path for packaging tests."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text('[project]\nname = "gradeflow"\nversion = "1.2.3"\n', encoding="utf-8")
    (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (root / "Makefile").write_text("run:\n\tuv run gradeflow\n", encoding="utf-8")
    _write_exe(root / "gradeflow.sh", "#!/usr/bin/env bash\nexec uv run gradeflow \"$@\"\n")
    _write_exe(root / "install.sh", "#!/usr/bin/env bash\necho ok\n")
    (root / "src" / "gradeflow").mkdir(parents=True, exist_ok=True)
    (root / "src" / "gradeflow" / "__init__.py").write_text("", encoding="utf-8")
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "rules.toml").write_text("[gpa]\nungraded_policy = 'treat_as_zero'\n", encoding="utf-8")
    (root / "templates").mkdir(parents=True, exist_ok=True)
    (root / "templates" / "output_template.xlsx").write_bytes(b"PK\x03\x04fake")
    _write_exe(root / "scripts" / "fetch_vendor.py", "#!/usr/bin/env python3\nprint('ok')\n")
    (root / "vendor").mkdir(parents=True, exist_ok=True)
    (root / "vendor" / "versions.txt").write_text("# versions\n", encoding="utf-8")

    # Runtime dirs with .gitkeep + real data that MUST be excluded.
    for d in ("input", "output", "data"):
        (root / d).mkdir(parents=True, exist_ok=True)
        (root / d / ".gitkeep").write_text("", encoding="utf-8")
    (root / "input" / "secret_students.xlsx").write_bytes(b"real student data")
    (root / "output" / "exported.xlsx").write_bytes(b"real output")
    (root / "data" / "XNTHK3").mkdir(parents=True, exist_ok=True)
    (root / "data" / "XNTHK3" / "grades.db").write_bytes(b"sqlite")

    # Dev junk that MUST be excluded.
    (root / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
    (root / ".venv" / "bin" / "python").write_text("", encoding="utf-8")
    (root / "src" / "gradeflow" / "__pycache__").mkdir(parents=True, exist_ok=True)
    (root / "src" / "gradeflow" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
    (root / ".pytest_cache" / "v").mkdir(parents=True, exist_ok=True)

    # Clean shallow .git/
    (root / ".git").mkdir(parents=True, exist_ok=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    git_cfg = '[remote "origin"]\n\turl = https://github.com/Dringaling/GradeFlow.git\n'
    if dirty_git_token:
        git_cfg += '\textraheader = AUTHORIZATION: basic x-access-token:ghp_secret123\n'
    (root / ".git" / "config").write_text(git_cfg, encoding="utf-8")

    if include_bins:
        _write_exe(root / "vendor" / "fzf" / "x86_64" / "fzf", "#!/usr/bin/env bash\necho 0.75.0\n")
        _write_exe(root / "vendor" / "gum" / "x86_64" / "gum", "#!/usr/bin/env bash\necho 2.0.2\n")

    return root


def test_package_release_creates_versioned_root_with_git_bins_and_no_junk(tmp_path: Path) -> None:
    """Release tar.gz extracts into a single GradeFlow-vX.Y.Z/ dir with .git, vendor bins, .gitkeep, and .gradeflow-release."""
    mod = _load_package_module()
    fake_repo = _create_fake_release_repo(tmp_path / "repo")
    out_archive = tmp_path / "dist" / "gradeflow-linux-x86_64.tar.gz"

    mod.package_release(
        root_dir=fake_repo,
        tag="v1.2.3",
        target_os="linux",
        arch="x86_64",
        output_path=out_archive,
    )
    assert out_archive.is_file()

    extract_dir = tmp_path / "extracted"
    extract_dir.mkdir()
    with tarfile.open(out_archive, "r:gz") as tar:
        names = tar.getnames()
        assert names, "Archive must not be empty"
        assert all(n == "GradeFlow-v1.2.3" or n.startswith("GradeFlow-v1.2.3/") for n in names), (
            f"Archive must not be flat; got entries like: {names[:5]}"
        )
        tar.extractall(extract_dir, filter="data")

    root = extract_dir / "GradeFlow-v1.2.3"
    assert (root / "gradeflow.sh").is_file()
    assert (root / "install.sh").is_file()
    assert (root / ".git" / "HEAD").is_file()
    assert (root / "input" / ".gitkeep").is_file()
    assert (root / "output" / ".gitkeep").is_file()
    assert (root / "data" / ".gitkeep").is_file()
    assert (root / "vendor" / "fzf" / "x86_64" / "fzf").is_file()
    assert (root / "vendor" / "gum" / "x86_64" / "gum").is_file()

    # Executable bits preserved
    for exe in (
        root / "gradeflow.sh",
        root / "install.sh",
        root / "vendor" / "fzf" / "x86_64" / "fzf",
        root / "vendor" / "gum" / "x86_64" / "gum",
    ):
        assert bool(exe.stat().st_mode & stat.S_IXUSR), f"Missing +x on {exe}"

    # Release marker present and valid JSON
    marker = root / ".gradeflow-release"
    assert marker.is_file()
    meta = json.loads(marker.read_text(encoding="utf-8"))
    assert meta["tag"] == "v1.2.3"
    assert meta["os"] == "linux"
    assert meta["arch"] == "x86_64"

    # Junk and real student data excluded
    assert not (root / ".venv").exists()
    assert not (root / ".pytest_cache").exists()
    assert not (root / "src" / "gradeflow" / "__pycache__").exists()
    assert not (root / "input" / "secret_students.xlsx").exists()
    assert not (root / "output" / "exported.xlsx").exists()
    assert not (root / "data" / "XNTHK3" / "grades.db").exists()


def test_package_release_fails_when_vendor_binaries_missing(tmp_path: Path) -> None:
    """Packaging aborts with a clear Vietnamese error if fzf or gum binary is missing."""
    mod = _load_package_module()
    fake_repo = _create_fake_release_repo(tmp_path / "repo", include_bins=False)
    out_archive = tmp_path / "dist" / "gradeflow-linux-x86_64.tar.gz"

    with pytest.raises(ValueError, match="binary|fzf|gum"):
        mod.package_release(
            root_dir=fake_repo,
            tag="v1.2.3",
            target_os="linux",
            arch="x86_64",
            output_path=out_archive,
        )
    assert not out_archive.exists()


def test_package_release_rejects_git_credentials_and_bad_tag(tmp_path: Path) -> None:
    """Packaging rejects credentials in .git/config and malformed tags."""
    mod = _load_package_module()
    dirty_repo = _create_fake_release_repo(tmp_path / "dirty_repo", dirty_git_token=True)
    out_archive = tmp_path / "dist" / "out.tar.gz"

    with pytest.raises(ValueError, match="token|credential|bảo mật"):
        mod.package_release(
            root_dir=dirty_repo,
            tag="v1.2.3",
            target_os="linux",
            arch="x86_64",
            output_path=out_archive,
        )

    clean_repo = _create_fake_release_repo(tmp_path / "clean_repo")
    with pytest.raises(ValueError, match="tag|vX.Y.Z"):
        mod.package_release(
            root_dir=clean_repo,
            tag="1.2.3",
            target_os="linux",
            arch="x86_64",
            output_path=out_archive,
        )


def test_gradeflow_sh_invokes_uv_directly_without_make(tmp_path: Path) -> None:
    """gradeflow.sh runs 'uv run gradeflow' directly without needing 'make' on PATH."""
    launcher = REPO_ROOT / "gradeflow.sh"
    fake_bin = tmp_path / "bin"
    log_file = tmp_path / "uv.log"
    _write_exe(fake_bin / "uv", f'#!/usr/bin/env bash\nprintf "%s|%s\\n" "$PWD" "$*" >> "{log_file}"\n')

    symlink_path = fake_bin / "gradeflow"
    symlink_path.symlink_to(launcher)

    # Restrict PATH so 'make' is not available at all.
    env = {"HOME": str(tmp_path), "PATH": f"{fake_bin}:/usr/bin:/bin"}
    res = subprocess.run(
        [str(symlink_path), "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    assert log_file.read_text(encoding="utf-8").strip() == f"{REPO_ROOT}|run gradeflow --help"


def test_install_sh_creates_runtime_dirs_and_defaults_no_dev_for_release(tmp_path: Path) -> None:
    """When .gradeflow-release exists, install.sh defaults to --no-dev and creates input/output/data."""
    fake_root = tmp_path / "GradeFlow-v1.2.3"
    fake_root.mkdir()
    (fake_root / ".gradeflow-release").write_text('{"tag":"v1.2.3"}', encoding="utf-8")
    (fake_root / "install.sh").write_text((REPO_ROOT / "install.sh").read_text(encoding="utf-8"), encoding="utf-8")
    (fake_root / "install.sh").chmod(0o755)
    _write_exe(fake_root / "gradeflow.sh", "#!/usr/bin/env bash\necho ran\n")
    (fake_root / "scripts").mkdir()
    (fake_root / "scripts" / "fetch_vendor.py").write_text("print('ok')\n", encoding="utf-8")

    fake_home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    log_file = tmp_path / "calls.log"
    _write_exe(fake_bin / "uv", f'#!/usr/bin/env bash\nprintf "uv %s\\n" "$*" >> "{log_file}"\n')
    _write_exe(fake_bin / "python3", f'#!/usr/bin/env bash\nprintf "python3 %s\\n" "$*" >> "{log_file}"\n')

    env = {"HOME": str(fake_home), "PATH": f"{fake_bin}:/usr/bin:/bin"}
    res = subprocess.run(["bash", str(fake_root / "install.sh")], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    assert "uv sync --no-dev" in log_file.read_text(encoding="utf-8")
    assert (fake_root / "input").is_dir()
    assert (fake_root / "output").is_dir()
    assert (fake_root / "data").is_dir()


def test_install_sh_errors_clearly_when_uv_missing(tmp_path: Path) -> None:
    """install.sh fails with a helpful Vietnamese message when uv is not installed."""
    fake_home = tmp_path / "home"
    fake_bin = tmp_path / "minimal_bin"
    fake_bin.mkdir()
    # Provide basic POSIX utilities (dirname) without uv.
    for util in ("dirname", "mkdir", "chmod", "ln", "rm"):
        src = Path("/usr/bin") / util
        if not src.exists():
            src = Path("/bin") / util
        if src.exists():
            (fake_bin / util).symlink_to(src)

    env = {"HOME": str(fake_home), "PATH": str(fake_bin)}
    res = subprocess.run(
        ["/bin/bash", str(REPO_ROOT / "install.sh")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "uv" in res.stderr.lower()
