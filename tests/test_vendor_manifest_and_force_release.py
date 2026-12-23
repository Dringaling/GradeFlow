"""Tests for external vendor/versions.txt manifest and release.sh --force support."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_vendor  # noqa: E402


def test_load_vendor_specs_reads_versions_txt_with_real_hashes() -> None:
    """vendor/versions.txt provides pinned fzf/gum metadata with real 64-hex SHA-256 hashes."""
    manifest_path = REPO_ROOT / "vendor" / "versions.txt"
    assert manifest_path.is_file(), "vendor/versions.txt must exist"

    specs = fetch_vendor.load_vendor_specs(manifest_path)
    by_name = {spec.name: spec for spec in specs}
    assert set(by_name.keys()) == {"fzf", "gum"}
    assert by_name["fzf"].version == "0.75.0"
    assert by_name["fzf"].sha256 == "0d6640f83582d991cf429754baad64b07e3a4e439a6019670f4b91da1314141c"
    assert by_name["gum"].version == "2.0.2"
    assert by_name["gum"].sha256 == "d842e06d93dbed90af48cb8dd10698db6f22e331fc40346bb37bbc753109edc2"


def test_release_sh_force_deletes_local_and_remote_tag_then_recreates(tmp_path: Path) -> None:
    """--force deletes existing local/remote tag, recreates it on HEAD, pushes HEAD then tag."""
    import tomllib

    release_script = REPO_ROOT / "scripts" / "release.sh"
    current_ver = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    tag = f"v{current_ver}"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True)
    log_file = tmp_path / "release.log"

    git_stub = fake_bin / "git"
    git_stub.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
if [ "$1" = "status" ]; then exit 0; fi
if [ "$1" = "rev-parse" ]; then exit 0; fi
printf "git %s\\n" "$*" >> "{log_file}"
""",
        encoding="utf-8",
    )
    git_stub.chmod(0o755)

    make_stub = fake_bin / "make"
    make_stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    make_stub.chmod(0o755)

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res = subprocess.run(
        ["bash", str(release_script), tag, "--force"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert f"git tag -d {tag}" in lines
    assert f"git push origin :refs/tags/{tag}" in lines
    assert f"git tag -a {tag} -m Release {tag}" in lines
    assert lines.index("git push origin HEAD") < lines.index(f"git push origin {tag}")
