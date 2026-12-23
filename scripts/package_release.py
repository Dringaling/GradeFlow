#!/usr/bin/env python3
"""Package a clean, self-contained GradeFlow release archive wrapped in GradeFlow-<TAG>/.

Uses Python standard library only so it runs identically locally and in GitHub Actions.
"""

from __future__ import annotations

import argparse
import io
import json
from pathlib import Path
import re
import sys
import tarfile
import zipfile

TAG_PATTERN = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
FORBIDDEN_GIT_TOKENS = (
    "AUTHORIZATION:",
    "x-access-token",
    "ghp_",
    "github_pat_",
    "gho_",
)
EXCLUDED_TOP_DIRS = frozenset({".venv", "venv", "env", ".pytest_cache", ".ruff_cache", ".mypy_cache", "dist", ".update_tmp"})
EXCLUDED_DIR_NAMES = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"})
EXCLUDED_FILE_SUFFIXES = (".pyc", ".pyo", ".pyd", ".db", ".db-wal", ".db-shm")
RUNTIME_KEEP_ONLY_DIRS = frozenset({"input", "output", "data"})


def _find_vendor_binary(root_dir: Path, tool: str, target_os: str, arch: str) -> Path | None:
    """Locate a bundled vendor binary under either new vendor/{os}/{tool}/{arch} or legacy vendor/{tool}/{arch}."""
    exe_name = f"{tool}.exe" if target_os == "windows" else tool
    candidates = [
        root_dir / "vendor" / target_os / tool / arch / exe_name,
        root_dir / "vendor" / tool / arch / exe_name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _is_executable_entry(rel_posix: str, target_os: str) -> bool:
    """Return True if an archive entry should carry POSIX +x permissions (0o755)."""
    if target_os == "windows":
        return False
    if rel_posix in ("gradeflow.sh", "install.sh"):
        return True
    if rel_posix.startswith("scripts/") and (rel_posix.endswith(".sh") or rel_posix.endswith(".py")):
        return True
    if rel_posix.startswith("vendor/") and rel_posix.endswith(("/fzf", "/gum")):
        return True
    return False


def _validate_git_clean(root_dir: Path) -> None:
    """Verify .git/ exists and .git/config does not contain leaked credentials or tokens."""
    git_dir = root_dir / ".git"
    if not git_dir.is_dir():
        raise ValueError(f"Không tìm thấy thư mục '.git' trong '{root_dir}' để đóng gói bản clone.")
    git_config = git_dir / "config"
    if git_config.is_file():
        content = git_config.read_text(encoding="utf-8", errors="replace")
        for marker in FORBIDDEN_GIT_TOKENS:
            if marker in content:
                raise ValueError(
                    f"Lỗi bảo mật: phát hiện dấu hiệu token/credential ('{marker}') trong '{git_config}'. "
                    "Đã hủy đóng gói release."
                )


def _should_skip_rel(rel_parts: tuple[str, ...], *, target_os: str) -> bool:
    """Determine whether a relative path inside root_dir should be excluded from the release archive."""
    if not rel_parts:
        return True
    top = rel_parts[0]
    if top in EXCLUDED_TOP_DIRS or top in (".gradeflow-release", "gradeflow-win.log"):
        return True
    if top == ".git":
        return False
    if any(part in EXCLUDED_DIR_NAMES for part in rel_parts):
        return True
    if top in RUNTIME_KEEP_ONLY_DIRS:
        # Keep directory structure via .gitkeep and starter class_example guides only;
        # never leak real student input/output/DB files.
        if len(rel_parts) == 2 and rel_parts[1] == ".gitkeep":
            return False
        if top == "input" and rel_parts in (
            ("input", "class_example", "HUONG_DAN.txt"),
            ("input", "class_example", "output_example", "HUONG_DAN.txt"),
        ):
            return False
        return True
    if top == "config":
        # Never leak user local config/*.toml; ship only *.example.toml and classes/example.toml.
        rel_posix = "/".join(rel_parts)
        if rel_posix in ("config/rules.toml", "config/courses.toml"):
            return True
        if len(rel_parts) == 3 and rel_parts[1] == "classes" and rel_parts[2] != "example.toml":
            return True
    if top == "vendor" and len(rel_parts) >= 2:
        # Include versions.txt and only the matching OS vendor tree (or legacy vendor/fzf, vendor/gum).
        second = rel_parts[1]
        if second in ("linux", "windows") and second != target_os:
            return True
    last = rel_parts[-1]
    if last.endswith(EXCLUDED_FILE_SUFFIXES) or last.endswith(".env"):
        return True
    return False


def package_release(
    *,
    root_dir: Path,
    tag: str,
    target_os: str = "linux",
    arch: str = "x86_64",
    output_path: Path | None = None,
    require_git: bool = True,
) -> Path:
    """Build a structured release archive wrapped inside GradeFlow-<tag>/.

    Input:
        root_dir: GradeFlow repository root directory.
        tag: Release tag matching vX.Y.Z.
        target_os: Target OS ('linux' or 'windows').
        arch: Target architecture ('x86_64' or 'arm64').
        output_path: Destination archive path (.tar.gz for linux, .zip for windows).
        require_git: Require and validate a clean .git/ directory inside root_dir.
    Output:
        Path to the created archive. Raises ValueError on validation failure.
    """
    if not TAG_PATTERN.match(tag):
        raise ValueError(f"Định dạng tag '{tag}' không hợp lệ. Phải đúng dạng vX.Y.Z (ví dụ: v0.1.0).")
    if target_os not in ("linux", "windows"):
        raise ValueError(f"Hệ điều hành '{target_os}' không được hỗ trợ (chọn 'linux' hoặc 'windows').")

    required_files = ["pyproject.toml", "uv.lock", "vendor/versions.txt"]
    if target_os == "linux":
        required_files.extend(["gradeflow.sh", "install.sh"])
    else:
        required_files.extend(["gradeflow.bat", "scripts/gradeflow.ps1"])

    for rel in required_files:
        if not (root_dir / rel).is_file():
            raise ValueError(f"Thiếu file bắt buộc khi đóng gói release: '{rel}'.")

    for tool in ("fzf", "gum"):
        if _find_vendor_binary(root_dir, tool, target_os, arch) is None:
            raise ValueError(
                f"Thiếu binary '{tool}' đã tải sẵn cho {target_os}/{arch} trong thư mục vendor/. "
                "Hãy chạy 'python3 scripts/fetch_vendor.py --force' trước khi đóng gói."
            )

    if require_git:
        _validate_git_clean(root_dir)

    if output_path is None:
        ext = "zip" if target_os == "windows" else "tar.gz"
        output_path = root_dir / "dist" / f"gradeflow-{target_os}-{arch}.{ext}"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    top_folder = f"GradeFlow-{tag}"

    entries: list[tuple[Path, str]] = []
    for path in sorted(root_dir.rglob("*")):
        if not path.is_file() and not path.is_symlink():
            continue
        rel = path.relative_to(root_dir)
        if _should_skip_rel(rel.parts, target_os=target_os):
            continue
        entries.append((path, rel.as_posix()))

    # Guarantee input/.gitkeep, output/.gitkeep, data/.gitkeep exist inside the archive.
    existing_rels = {rel_posix for _, rel_posix in entries}
    synthetic_files: dict[str, bytes] = {
        ".gradeflow-release": (
            json.dumps({"tag": tag, "os": target_os, "arch": arch}, indent=2) + "\n"
        ).encode("utf-8"),
    }
    for d in ("input", "output", "data"):
        keep_rel = f"{d}/.gitkeep"
        if keep_rel not in existing_rels:
            synthetic_files[keep_rel] = b""

    tmp_output = output_path.with_suffix(output_path.suffix + ".tmp")
    try:
        if str(output_path).endswith(".zip"):
            with zipfile.ZipFile(tmp_output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for src_path, rel_posix in entries:
                    zf.write(src_path, arcname=f"{top_folder}/{rel_posix}")
                for rel_posix, data in sorted(synthetic_files.items()):
                    zf.writestr(f"{top_folder}/{rel_posix}", data)
        else:
            with tarfile.open(tmp_output, "w:gz") as tar:
                for src_path, rel_posix in entries:
                    arcname = f"{top_folder}/{rel_posix}"
                    info = tar.gettarinfo(str(src_path), arcname=arcname)
                    if _is_executable_entry(rel_posix, target_os):
                        info.mode = 0o755
                    if src_path.is_symlink():
                        tar.addfile(info)
                    else:
                        with src_path.open("rb") as fh:
                            tar.addfile(info, fh)
                for rel_posix, data in sorted(synthetic_files.items()):
                    info = tarfile.TarInfo(name=f"{top_folder}/{rel_posix}")
                    info.size = len(data)
                    info.mode = 0o644
                    tar.addfile(info, io.BytesIO(data))
        tmp_output.replace(output_path)
    finally:
        if tmp_output.exists():
            tmp_output.unlink()

    print(f"[Hoàn tất] Đã đóng gói bản release '{top_folder}' tại {output_path} ({len(entries)} tệp).")
    return output_path


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for scripts/package_release.py."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description="Đóng gói bản phát hành GradeFlow có cấu trúc thư mục GradeFlow-vX.Y.Z/ và sẵn binary vendor."
    )
    parser.add_argument("--tag", required=True, help="Tag phiên bản dạng vX.Y.Z (ví dụ: v0.1.0).")
    parser.add_argument("--os", dest="target_os", choices=["linux", "windows"], default="linux")
    parser.add_argument("--arch", choices=["x86_64", "arm64"], default="x86_64")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Thư mục gốc GradeFlow (mặc định: thư mục cha của scripts/).",
    )
    parser.add_argument("--output", type=Path, default=None, help="Đường dẫn file gói nén đầu ra.")
    parser.add_argument("--allow-no-git", action="store_true", help="Không bắt buộc thư mục .git/ (chỉ dùng cho test).")
    args = parser.parse_args(argv)

    try:
        package_release(
            root_dir=args.root,
            tag=args.tag,
            target_os=args.target_os,
            arch=args.arch,
            output_path=args.output,
            require_git=not args.allow_no_git,
        )
    except Exception as exc:
        print(f"[Lỗi] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
