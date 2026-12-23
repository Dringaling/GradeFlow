#!/usr/bin/env python3
"""Safe A-B self-updater for installed GradeFlow releases (stdlib-only).

Skips automatically when GRADEFLOW_NO_UPDATE=1 or when .gradeflow-release is absent (dev repo).
Downloads the latest release archive into .update_tmp/ inside the project directory, verifies
its structure, overlays only application files (preserving input/, output/, data/, and local
config/*.toml), cleans up .update_tmp/, and runs uv sync --no-dev.
"""

from __future__ import annotations

import argparse
import io
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
import zipfile

REPO_SLUG = "Dringaling/GradeFlow"
LATEST_RELEASE_URL = f"https://github.com/{REPO_SLUG}/releases/latest"
DEFAULT_TIMEOUT_SECONDS = 5

# Only these application paths are overlaid from an update archive.
# User runtime directories (input/, output/, data/) and local config/*.toml are NEVER touched.
APP_UPDATE_PATHS = (
    "src",
    "scripts",
    "vendor",
    "templates",
    "assets",
    "pyproject.toml",
    "uv.lock",
    "Makefile",
    "gradeflow.sh",
    "gradeflow.bat",
    "install.sh",
    ".gradeflow-release",
    "config/rules.example.toml",
    "config/courses.example.toml",
    "config/classes/example.toml",
)


def _current_os() -> str:
    return "windows" if platform.system().lower().startswith("win") else "linux"


def _parse_semver(version_str: str) -> tuple[int, int, int] | None:
    cleaned = version_str.strip().lstrip("vV")
    match = re.match(r"^(\d+)\.(\d+)\.(\d+)$", cleaned)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def read_local_version(root_dir: Path) -> str | None:
    """Read [project].version from pyproject.toml."""
    pyproject = root_dir / "pyproject.toml"
    if not pyproject.is_file():
        return None
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        return str(data.get("project", {}).get("version", "")).strip() or None
    except Exception:
        return None


def _fetch_latest_tag(timeout: int = DEFAULT_TIMEOUT_SECONDS) -> str | None:
    """Resolve the latest release tag via GitHub's /releases/latest redirect (no API rate limit)."""
    req = urllib.request.Request(
        LATEST_RELEASE_URL,
        headers={"User-Agent": "GradeFlow-SelfUpdater"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl()
    match = re.search(r"/releases/tag/(v\d+\.\d+\.\d+)", final_url)
    return match.group(1) if match else None


def _download_bytes(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "GradeFlow-SelfUpdater"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _run_uv_sync(root_dir: Path) -> None:
    uv_bin = shutil.which("uv")
    if not uv_bin:
        return
    subprocess.run([uv_bin, "sync", "--no-dev"], cwd=root_dir, check=False)


def _extract_to_stage(archive_bytes: bytes, stage_dir: Path, target_os: str) -> Path:
    """Extract release archive into stage_dir and return the inner GradeFlow-vX.Y.Z/ root."""
    if target_os == "windows" or zipfile.is_zipfile(io.BytesIO(archive_bytes)):
        with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as zf:
            zf.extractall(stage_dir)
    else:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tar:
            try:
                tar.extractall(stage_dir, filter="data")
            except TypeError:
                tar.extractall(stage_dir)

    subdirs = [p for p in stage_dir.iterdir() if p.is_dir()]
    if len(subdirs) == 1 and (subdirs[0] / "pyproject.toml").is_file():
        return subdirs[0]
    if (stage_dir / "pyproject.toml").is_file():
        return stage_dir
    raise ValueError("Gói cập nhật không hợp lệ (thiếu pyproject.toml).")


def _overlay_app_files(source_root: Path, target_root: Path) -> None:
    """Copy verified application paths from source_root into target_root without touching user data."""
    for rel in APP_UPDATE_PATHS:
        src = source_root / rel
        dst = target_root / rel
        if not src.exists():
            continue
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def check_and_update(
    root_dir: Path,
    *,
    target_os: str | None = None,
    arch: str = "x86_64",
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> bool:
    """Check GitHub latest release and perform A-B update in .update_tmp/ if newer.

    Input:
        root_dir: GradeFlow installation directory.
        target_os: 'linux' or 'windows' (defaults to current OS).
        arch: Architecture string (default 'x86_64').
        timeout: Network timeout in seconds for the latest-release check.
    Output:
        True if an update was applied, False if skipped/up-to-date/failed gracefully.
    """
    if os.environ.get("GRADEFLOW_NO_UPDATE", "").strip() in ("1", "true", "TRUE", "yes"):
        return False
    if not (root_dir / ".gradeflow-release").is_file():
        return False

    local_ver_str = read_local_version(root_dir)
    local_ver = _parse_semver(local_ver_str or "")
    if local_ver is None:
        return False

    try:
        latest_tag = _fetch_latest_tag(timeout=timeout)
    except Exception:
        print("[Cập nhật] Không thể kiểm tra bản mới (mất mạng hoặc quá thời gian). Tiếp tục chạy bản hiện tại.")
        return False

    latest_ver = _parse_semver(latest_tag or "")
    if latest_ver is None or latest_ver <= local_ver:
        return False

    os_name = target_os or _current_os()
    asset_name = f"gradeflow-{os_name}-{arch}.{'zip' if os_name == 'windows' else 'tar.gz'}"
    download_url = f"https://github.com/{REPO_SLUG}/releases/download/{latest_tag}/{asset_name}"

    print(f"[Cập nhật] Phát hiện phiên bản mới {latest_tag} (hiện tại: v{local_ver_str}). Đang tải về vùng tạm...")
    stage_dir = root_dir / ".update_tmp"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    try:
        archive_bytes = _download_bytes(download_url)
        extracted_root = _extract_to_stage(archive_bytes, stage_dir, os_name)
        _overlay_app_files(extracted_root, root_dir)
        _run_uv_sync(root_dir)
        print(f"[Cập nhật] Đã nâng cấp thành công lên {latest_tag} (giữ nguyên cấu hình & dữ liệu local).")
        return True
    except Exception as exc:
        print(f"[Cập nhật] Bỏ qua cập nhật do lỗi: {exc}. Tiếp tục chạy bản hiện tại.")
        return False
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Kiểm tra và tự động cập nhật GradeFlow theo mô hình A-B.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Thư mục gốc GradeFlow.",
    )
    parser.add_argument("--os", dest="target_os", choices=["linux", "windows"], default=None)
    parser.add_argument("--arch", default="x86_64")
    args = parser.parse_args(argv)
    check_and_update(args.root, target_os=args.target_os, arch=args.arch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
