"""Failed-first tests for stdlib-only scripts/fetch_vendor.py (no real network calls)."""

import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tarfile
from unittest.mock import MagicMock, patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fetch_vendor  # noqa: E402


def _make_tar_gz_bytes(member_name: str, payload: bytes) -> tuple[bytes, str]:
    """Create an in-memory .tar.gz containing one executable file and return (bytes, sha256)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo(name=member_name)
        info.size = len(payload)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(payload))
    raw = buf.getvalue()
    return raw, hashlib.sha256(raw).hexdigest()


def test_sha256_mismatch_aborts_and_does_not_overwrite_binary(tmp_path: Path) -> None:
    """Wrong SHA-256 deletes temp file, raises ValueError in Vietnamese, keeps old binary."""
    raw, _good_hash = _make_tar_gz_bytes("fzf", b"new-binary")
    dest_dir = tmp_path / "vendor" / "linux" / "fzf" / "x86_64"
    dest_dir.mkdir(parents=True)
    old_bin = dest_dir / "fzf"
    old_bin.write_bytes(b"old-binary")

    spec = fetch_vendor.VendorSpec(
        name="fzf",
        version="0.75.0",
        url="https://example.invalid/fzf.tar.gz",
        sha256="0" * 64,
        archive_member="fzf",
    )

    with patch("fetch_vendor._download_bytes", return_value=raw):
        with pytest.raises(ValueError) as exc_info:
            fetch_vendor.install_vendor_binary(spec, tmp_path, force=True)

    assert "SHA-256" in str(exc_info.value)
    assert old_bin.read_bytes() == b"old-binary"


def test_valid_sha256_extracts_executable_binary(tmp_path: Path) -> None:
    """Matching SHA-256 extracts the binary to vendor/<name>/x86_64/<name> with +x mode."""
    raw, good_hash = _make_tar_gz_bytes("fzf", b"fake-fzf-bin")
    spec = fetch_vendor.VendorSpec(
        name="fzf",
        version="0.75.0",
        url="https://example.invalid/fzf.tar.gz",
        sha256=good_hash,
        archive_member="fzf",
    )

    with patch("fetch_vendor._download_bytes", return_value=raw):
        target = fetch_vendor.install_vendor_binary(spec, tmp_path, force=True)

    assert target == tmp_path / "vendor" / "linux" / "fzf" / "x86_64" / "fzf"
    assert target.read_bytes() == b"fake-fzf-bin"
    assert target.stat().st_mode & 0o111


def test_skips_download_when_matching_version_installed(tmp_path: Path) -> None:
    """Existing binary reporting the pinned version skips download unless --force is passed."""
    dest_dir = tmp_path / "vendor" / "linux" / "fzf" / "x86_64"
    dest_dir.mkdir(parents=True)
    bin_path = dest_dir / "fzf"
    bin_path.write_bytes(b"bin")
    bin_path.chmod(0o755)

    spec = fetch_vendor.VendorSpec(
        name="fzf",
        version="0.75.0",
        url="https://example.invalid/fzf.tar.gz",
        sha256="a" * 64,
        archive_member="fzf",
    )

    mock_proc = MagicMock(returncode=0, stdout="0.75.0 (c7bf2b8e)\n")
    with patch("fetch_vendor.subprocess.run", return_value=mock_proc):
        with patch("fetch_vendor._download_bytes") as mock_dl:
            fetch_vendor.install_vendor_binary(spec, tmp_path, force=False)
    mock_dl.assert_not_called()


def test_script_imports_with_isolated_stdlib_python() -> None:
    """scripts/fetch_vendor.py runs with python3 -I without third-party dependencies."""
    script_path = SCRIPTS_DIR / "fetch_vendor.py"
    result = subprocess.run(
        [sys.executable, "-I", str(script_path), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "force" in result.stdout
