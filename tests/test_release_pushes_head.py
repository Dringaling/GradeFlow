"""Regression test ensuring release.sh pushes HEAD commit before pushing the tag."""

import os
from pathlib import Path
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_release_sh_pushes_head_before_tag(tmp_path: Path) -> None:
    """scripts/release.sh pushes the current commit before pushing the release tag."""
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
if [ "$1" = "rev-parse" ]; then exit 1; fi
printf "git %s\\n" "$*" >> "{log_file}"
""",
        encoding="utf-8",
    )
    git_stub.chmod(0o755)

    make_stub = fake_bin / "make"
    make_stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    make_stub.chmod(0o755)

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res = subprocess.run(["bash", str(release_script), tag], env=env, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr

    lines = log_file.read_text(encoding="utf-8").splitlines()
    push_head_idx = lines.index("git push origin HEAD")
    push_tag_idx = lines.index(f"git push origin {tag}")
    assert push_head_idx < push_tag_idx
