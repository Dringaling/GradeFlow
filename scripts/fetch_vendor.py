#!/usr/bin/env python3
"""Download, verify (SHA-256 + version), and install pinned fzf/gum binaries.

Supports both Linux (.tar.gz) and Windows (.zip) under vendor/{os}/{name}/{arch}/.
Uses Python standard library only so it runs standalone via python3 or uv.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import io
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile


@dataclass(frozen=True)
class VendorSpec:
    """Pinned release metadata for one bundled CLI binary."""

    name: str
    version: str
    url: str
    sha256: str
    archive_member: str
    arch: str = "x86_64"
    os_name: str = "linux"


DEFAULT_MANIFEST_NAME = "vendor/versions.txt"


def current_vendor_os() -> str:
    """Normalize platform.system() to 'linux' or 'windows'."""
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        return "windows"
    return "linux"


def load_vendor_specs(manifest_path: Path, *, target_os: str | None = None) -> tuple[VendorSpec, ...]:
    """Read pinned vendor binary definitions from vendor/versions.txt.

    Input:
        manifest_path: Path to a pipe-delimited versions.txt file
            (os|name|version|arch|sha256|url|archive_member).
        target_os: Optional filter ('linux', 'windows', or None/'all' for all entries).
    Output:
        Tuple of VendorSpec entries. Raises ValueError on missing or malformed lines.
    """
    if not manifest_path.is_file():
        raise ValueError(f"Không tìm thấy file danh sách phiên bản vendor: {manifest_path}.")

    specs: list[VendorSpec] = []
    for line_no, raw_line in enumerate(manifest_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [item.strip() for item in line.split("|")]
        if len(parts) == 7 and all(parts):
            os_name, name, version, arch, sha256, url, archive_member = parts
        elif len(parts) == 6 and all(parts):
            os_name = "linux"
            name, version, arch, sha256, url, archive_member = parts
        else:
            raise ValueError(
                f"Dòng {line_no} trong '{manifest_path}' không đúng định dạng "
                "(cần: os|name|version|arch|sha256|url|archive_member)."
            )
        if target_os and target_os != "all" and os_name != target_os:
            continue
        specs.append(
            VendorSpec(
                os_name=os_name,
                name=name,
                version=version,
                arch=arch,
                sha256=sha256,
                url=url,
                archive_member=archive_member,
            )
        )
    return tuple(specs)


def _download_bytes(url: str) -> bytes:
    """Fetch a release archive over HTTPS directly by tag URL (avoids GitHub API limits)."""
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def _matches_installed_version(binary_path: Path, expected_version: str, *, os_name: str) -> bool:
    """Return True when binary_path exists and (when runnable on host OS) reports expected_version."""
    if not binary_path.is_file():
        return False
    # Cross-OS binary cannot be executed on the host; presence check only when not forced.
    if os_name != current_vendor_os():
        return True
    try:
        result = subprocess.run(
            [str(binary_path), "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0 and expected_version in result.stdout


def _extract_archive_member(archive_bytes: bytes, spec: VendorSpec, temp_path: Path) -> None:
    """Extract the pinned binary from either a .zip or .tar.gz archive."""
    bin_filename = f"{spec.name}.exe" if spec.os_name == "windows" else spec.name
    if spec.url.lower().endswith(".zip") or zipfile.is_zipfile(io.BytesIO(archive_bytes)):
        with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as zf:
            chosen = None
            for info in zf.infolist():
                norm = info.filename.replace("\\", "/")
                if norm == spec.archive_member or norm.endswith(f"/{bin_filename}") or norm == bin_filename:
                    chosen = info
                    break
            if chosen is None:
                raise ValueError(
                    f"Không tìm thấy binary '{spec.archive_member}' trong gói nén zip của '{spec.name}'."
                )
            with zf.open(chosen) as src, temp_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        return

    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tar:
        member = None
        for candidate in tar.getmembers():
            if candidate.name == spec.archive_member or candidate.name.endswith(f"/{bin_filename}"):
                member = candidate
                break
        if member is None:
            raise ValueError(
                f"Không tìm thấy binary '{spec.archive_member}' trong gói nén của '{spec.name}'."
            )
        extracted = tar.extractfile(member)
        if extracted is None:
            raise ValueError(f"Không thể giải nén binary '{spec.name}'.")
        with temp_path.open("wb") as out_file:
            shutil.copyfileobj(extracted, out_file)


def install_vendor_binary(spec: VendorSpec, root_dir: Path, *, force: bool = False) -> Path:
    """Download, verify SHA-256, and extract one pinned binary into vendor/{os}/{name}/{arch}/.

    Input:
        spec: Pinned VendorSpec describing OS, URL, version, and expected SHA-256.
        root_dir: GradeFlow repository root directory.
        force: Re-download even if a matching version is already installed.
    Output:
        Path to the installed executable binary. Raises ValueError on checksum mismatch.
    """
    bin_filename = f"{spec.name}.exe" if spec.os_name == "windows" else spec.name
    target_path = root_dir / "vendor" / spec.os_name / spec.name / spec.arch / bin_filename
    if not force and _matches_installed_version(target_path, spec.version, os_name=spec.os_name):
        print(f"[Bỏ qua] '{spec.name}' ({spec.os_name}) đã cài đúng phiên bản {spec.version} tại {target_path}.")
        return target_path

    if spec.sha256.startswith("REPLACE_WITH_"):
        raise ValueError(
            f"Chưa cấu hình mã băm SHA-256 chính thức cho '{spec.name}' phiên bản {spec.version}. "
            "Hãy cập nhật vendor/versions.txt trước khi tải."
        )

    print(f"[Tải xuống] Đang tải '{spec.name}' v{spec.version} ({spec.os_name}/{spec.arch}) từ {spec.url}...")
    archive_bytes = _download_bytes(spec.url)
    actual_sha256 = hashlib.sha256(archive_bytes).hexdigest()
    if actual_sha256.lower() != spec.sha256.lower():
        raise ValueError(
            f"Lỗi xác thực SHA-256 cho '{spec.name}': "
            f"kỳ vọng={spec.sha256}, thực tế={actual_sha256}. Đã hủy để bảo vệ binary cũ."
        )

    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target_path.with_suffix(target_path.suffix + ".tmp")
    try:
        _extract_archive_member(archive_bytes, spec, temp_path)
        if spec.os_name != "windows":
            temp_path.chmod(0o755)
        temp_path.replace(target_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    print(f"[Hoàn tất] Đã cài '{spec.name}' v{spec.version} tại {target_path}.")
    return target_path


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for fetching pinned vendor binaries."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description="Tải và xác thực SHA-256 cho binary fzf và gum vào thư mục vendor/{os}/{tool}/{arch}/."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Buộc tải lại dù binary đúng phiên bản đã tồn tại.",
    )
    parser.add_argument(
        "--os",
        dest="target_os",
        choices=["linux", "windows", "all"],
        default=current_vendor_os(),
        help="Hệ điều hành cần tải binary (mặc định: tự nhận diện theo máy hiện tại).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Thư mục gốc GradeFlow (mặc định: thư mục cha của scripts/).",
    )
    args = parser.parse_args(argv)

    try:
        manifest_path = args.root / DEFAULT_MANIFEST_NAME
        specs = load_vendor_specs(manifest_path, target_os=args.target_os)
        if not specs:
            raise ValueError(f"Không có cấu hình vendor nào cho OS '{args.target_os}' trong '{manifest_path}'.")
        for spec in specs:
            install_vendor_binary(spec, args.root, force=args.force)
    except Exception as exc:
        print(f"[Lỗi] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
