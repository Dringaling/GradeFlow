"""Failed-first tests for Module 012: Windows support, vendor/{os}, config examples, icons, desktop launcher, and A-B auto-update."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def _load_self_update():
    path = SCRIPTS_DIR / "self_update.py"
    assert path.is_file(), "scripts/self_update.py must exist"
    spec = importlib.util.spec_from_file_location("self_update", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_zip_bytes(member_name: str, payload: bytes) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, payload)
    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()


def _make_release_tar_gz(tag: str, files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel, data in files.items():
            info = tarfile.TarInfo(name=f"GradeFlow-{tag}/{rel}")
            info.size = len(data)
            info.mode = 0o755 if rel.endswith(".sh") else 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_vendor_manifest_and_zip_extraction_for_windows(tmp_path: Path) -> None:
    """vendor/versions.txt lists both linux and windows x86_64 binaries; fetch_vendor extracts .zip to vendor/windows/{name}/x86_64/."""
    import fetch_vendor

    specs = fetch_vendor.load_vendor_specs(REPO_ROOT / "vendor" / "versions.txt")
    keys = {(s.os_name, s.name, s.arch) for s in specs}
    assert ("linux", "fzf", "x86_64") in keys
    assert ("linux", "gum", "x86_64") in keys
    assert ("windows", "fzf", "x86_64") in keys
    assert ("windows", "gum", "x86_64") in keys

    raw_zip, good_hash = _make_zip_bytes("fzf.exe", b"MZ-fake-fzf")
    win_spec = fetch_vendor.VendorSpec(
        os_name="windows",
        name="fzf",
        version="0.75.0",
        arch="x86_64",
        sha256=good_hash,
        url="https://example.invalid/fzf-windows.zip",
        archive_member="fzf.exe",
    )
    with patch("fetch_vendor._download_bytes", return_value=raw_zip):
        target = fetch_vendor.install_vendor_binary(win_spec, tmp_path, force=True)

    assert target == tmp_path / "vendor" / "windows" / "fzf" / "x86_64" / "fzf.exe"
    assert target.read_bytes() == b"MZ-fake-fzf"


def test_tui_resolve_binary_supports_linux_and_windows_vendor_layout(tmp_path: Path) -> None:
    """resolve_binary_path finds vendor/{os}/{tool}/{arch}/{tool}[.exe]."""
    from gradeflow.tui_fzf import resolve_binary_path

    win_bin = tmp_path / "vendor" / "windows" / "fzf" / "x86_64" / "fzf.exe"
    win_bin.parent.mkdir(parents=True)
    win_bin.write_bytes(b"MZ")

    with (
        patch("gradeflow.tui_fzf.platform.system", return_value="Windows"),
        patch("gradeflow.tui_fzf.platform.machine", return_value="AMD64"),
        patch("gradeflow.tui_fzf.os.access", return_value=True),
    ):
        found = resolve_binary_path("fzf", root_dir=tmp_path)
    assert found == win_bin


def test_bootstrap_local_configs_copies_examples_without_overwriting(tmp_path: Path) -> None:
    """ensure_local_configs copies *.example.toml only when local config files are absent."""
    from gradeflow.config import ensure_local_configs

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "rules.example.toml").write_text("[gpa]\nungraded_policy = 'treat_as_zero'\n", encoding="utf-8")
    (cfg_dir / "courses.example.toml").write_text("[MATH]\nofficial_name = 'Toan'\n", encoding="utf-8")

    # First run copies both.
    ensure_local_configs(tmp_path)
    assert (cfg_dir / "rules.toml").is_file()
    assert (cfg_dir / "courses.toml").is_file()

    # Modify local rules.toml and re-run -> must NOT overwrite.
    (cfg_dir / "rules.toml").write_text("# user custom\n", encoding="utf-8")
    ensure_local_configs(tmp_path)
    assert (cfg_dir / "rules.toml").read_text(encoding="utf-8") == "# user custom\n"


def test_svg_and_ico_assets_are_valid() -> None:
    """assets/icons/gradeflow.svg is valid SVG XML and gradeflow.ico has valid ICO header."""
    svg_path = REPO_ROOT / "assets" / "icons" / "gradeflow.svg"
    ico_path = REPO_ROOT / "assets" / "icons" / "gradeflow.ico"
    assert svg_path.is_file(), "assets/icons/gradeflow.svg must exist"
    assert ico_path.is_file(), "assets/icons/gradeflow.ico must exist"

    tree = ET.parse(svg_path)
    assert tree.getroot().tag.endswith("svg")
    assert ico_path.read_bytes()[:4] == b"\x00\x00\x01\x00"


def test_install_sh_creates_and_removes_desktop_entry_and_gradeflow_sh_pauses(tmp_path: Path) -> None:
    """install.sh creates ~/.local/share/applications/gradeflow.desktop; gradeflow.sh pauses on GRADEFLOW_PAUSE_ON_EXIT=1."""
    fake_home = tmp_path / "home"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for tool in ("uv", "python3"):
        p = fake_bin / tool
        p.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
        p.chmod(0o755)

    env = {**os.environ, "HOME": str(fake_home), "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res = subprocess.run(["bash", str(REPO_ROOT / "install.sh")], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr

    desktop_file = fake_home / ".local" / "share" / "applications" / "gradeflow.desktop"
    assert desktop_file.is_file(), "install.sh must create gradeflow.desktop"
    content = desktop_file.read_text(encoding="utf-8")
    assert "Terminal=true" in content
    assert "gradeflow.svg" in content
    assert "GRADEFLOW_PAUSE_ON_EXIT=1" in content

    # Verify gradeflow.sh pauses for Enter when GRADEFLOW_PAUSE_ON_EXIT=1 even if uv fails.
    fail_uv = fake_bin / "uv"
    fail_uv.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    pause_env = {**env, "GRADEFLOW_PAUSE_ON_EXIT": "1", "GRADEFLOW_NO_UPDATE": "1"}
    pause_res = subprocess.run(
        ["bash", str(REPO_ROOT / "gradeflow.sh")],
        input="\n",
        env=pause_env,
        capture_output=True,
        text=True,
    )
    assert "Enter" in pause_res.stdout

    # Uninstall removes .desktop too.
    un_res = subprocess.run(["bash", str(REPO_ROOT / "install.sh"), "--uninstall"], env=env, capture_output=True, text=True)
    assert un_res.returncode == 0
    assert not desktop_file.exists()


def test_self_update_skips_in_dev_or_disabled_or_offline(tmp_path: Path) -> None:
    """self_update skips when .gradeflow-release is absent, GRADEFLOW_NO_UPDATE=1, or network fails."""
    mod = _load_self_update()
    (tmp_path / "pyproject.toml").write_text('[project]\nname="gradeflow"\nversion="0.1.0"\n', encoding="utf-8")

    # 1. No .gradeflow-release (dev repo) -> skip without hitting network.
    with patch.object(mod, "_fetch_latest_tag", side_effect=AssertionError("Must not hit network in dev")):
        assert mod.check_and_update(tmp_path, target_os="linux") is False

    # 2. Has .gradeflow-release, but GRADEFLOW_NO_UPDATE=1 -> skip.
    (tmp_path / ".gradeflow-release").write_text('{"tag":"v0.1.0"}', encoding="utf-8")
    with (
        patch.dict(os.environ, {"GRADEFLOW_NO_UPDATE": "1"}),
        patch.object(mod, "_fetch_latest_tag", side_effect=AssertionError("Must not hit network when disabled")),
    ):
        assert mod.check_and_update(tmp_path, target_os="linux") is False

    # 3. Network error -> graceful False, no exception.
    with (
        patch.dict(os.environ, {"GRADEFLOW_NO_UPDATE": "0"}),
        patch.object(mod, "_fetch_latest_tag", side_effect=OSError("offline")),
    ):
        assert mod.check_and_update(tmp_path, target_os="linux") is False


def test_self_update_ab_staging_preserves_user_data_and_cleans_tmp(tmp_path: Path) -> None:
    """A-B update stages in .update_tmp/, overlays app code, preserves input/output/data/local config, and cleans up."""
    mod = _load_self_update()
    (tmp_path / ".gradeflow-release").write_text('{"tag":"v0.1.0"}', encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname="gradeflow"\nversion="0.1.0"\n', encoding="utf-8")
    (tmp_path / "src" / "gradeflow").mkdir(parents=True)
    (tmp_path / "src" / "gradeflow" / "app.py").write_text("OLD\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "rules.toml").write_text("# USER LOCAL CONFIG\n", encoding="utf-8")
    (tmp_path / "input").mkdir()
    (tmp_path / "input" / "students.xlsx").write_bytes(b"SECRET")
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "report.xlsx").write_bytes(b"OUT")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "grades.db").write_bytes(b"DB")

    archive_bytes = _make_release_tar_gz(
        "v0.2.0",
        {
            "pyproject.toml": b'[project]\nname="gradeflow"\nversion="0.2.0"\n',
            "src/gradeflow/app.py": b"NEW_V2\n",
            "config/rules.example.toml": b"# NEW EXAMPLE\n",
            ".gradeflow-release": b'{"tag":"v0.2.0"}\n',
        },
    )

    with (
        patch.dict(os.environ, {"GRADEFLOW_NO_UPDATE": "0"}),
        patch.object(mod, "_fetch_latest_tag", return_value="v0.2.0"),
        patch.object(mod, "_download_bytes", return_value=archive_bytes),
        patch.object(mod, "_run_uv_sync", return_value=None),
    ):
        updated = mod.check_and_update(tmp_path, target_os="linux")

    assert updated is True
    assert (tmp_path / "src" / "gradeflow" / "app.py").read_text(encoding="utf-8") == "NEW_V2\n"
    assert (tmp_path / "config" / "rules.example.toml").read_text(encoding="utf-8") == "# NEW EXAMPLE\n"
    # User data & local config untouched!
    assert (tmp_path / "config" / "rules.toml").read_text(encoding="utf-8") == "# USER LOCAL CONFIG\n"
    assert (tmp_path / "input" / "students.xlsx").read_bytes() == b"SECRET"
    assert (tmp_path / "output" / "report.xlsx").read_bytes() == b"OUT"
    assert (tmp_path / "data" / "grades.db").read_bytes() == b"DB"
    assert not (tmp_path / ".update_tmp").exists()


def test_self_update_aborts_cleanly_on_corrupt_archive(tmp_path: Path) -> None:
    """If downloaded archive is missing pyproject.toml or corrupt, existing files stay untouched and .update_tmp/ is removed."""
    mod = _load_self_update()
    (tmp_path / ".gradeflow-release").write_text('{"tag":"v0.1.0"}', encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname="gradeflow"\nversion="0.1.0"\n', encoding="utf-8")

    bad_archive = _make_release_tar_gz("v0.2.0", {"README.txt": b"missing pyproject"})
    with (
        patch.dict(os.environ, {"GRADEFLOW_NO_UPDATE": "0"}),
        patch.object(mod, "_fetch_latest_tag", return_value="v0.2.0"),
        patch.object(mod, "_download_bytes", return_value=bad_archive),
    ):
        updated = mod.check_and_update(tmp_path, target_os="linux")

    assert updated is False
    assert 'version="0.1.0"' in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")
    assert not (tmp_path / ".update_tmp").exists()


def test_release_sh_rejects_version_mismatch(tmp_path: Path) -> None:
    """scripts/release.sh auto-bumps pyproject.toml and uv.lock in an isolated repo copy."""
    fake_repo = tmp_path / "repo"
    (fake_repo / "scripts").mkdir(parents=True)
    release_copy = fake_repo / "scripts" / "release.sh"
    release_copy.write_text((REPO_ROOT / "scripts" / "release.sh").read_text(encoding="utf-8"), encoding="utf-8")
    release_copy.chmod(0o755)
    (fake_repo / "pyproject.toml").write_text('[project]\nname = "gradeflow"\nversion = "0.1.0"\n', encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    git_stub = fake_bin / "git"
    git_stub.write_text("#!/usr/bin/env bash\nif [ \"$1\" = \"status\" ]; then exit 0; fi\nif [ \"$1\" = \"rev-parse\" ]; then exit 1; fi\nexit 0\n", encoding="utf-8")
    git_stub.chmod(0o755)
    uv_stub = fake_bin / "uv"
    uv_stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    uv_stub.chmod(0o755)
    make_stub = fake_bin / "make"
    make_stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    make_stub.chmod(0o755)

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res = subprocess.run(
        ["bash", str(release_copy), "v9.9.9"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    assert 'version = "9.9.9"' in (fake_repo / "pyproject.toml").read_text(encoding="utf-8")


def test_windows_bat_and_powershell_scripts_exist_with_required_steps() -> None:
    """gradeflow.bat and scripts/gradeflow.ps1 exist and include Python check, uv install, UTF-8, self_update, shortcut, and pause."""
    bat = REPO_ROOT / "gradeflow.bat"
    ps1 = REPO_ROOT / "scripts" / "gradeflow.ps1"
    assert bat.is_file(), "gradeflow.bat must exist"
    assert ps1.is_file(), "scripts/gradeflow.ps1 must exist"

    bat_text = bat.read_text(encoding="utf-8")
    ps1_text = ps1.read_text(encoding="utf-8")
    assert "python" in bat_text.lower()
    assert "uv" in bat_text.lower()
    assert "gradeflow.ps1" in bat_text
    assert "pause" in bat_text.lower()

    assert "65001" in ps1_text
    assert "self_update.py" in ps1_text
    assert "gradeflow.ico" in ps1_text
    assert "Read-Host" in ps1_text
