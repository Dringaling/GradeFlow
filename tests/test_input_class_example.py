"""Tests for Module 017: input/class_example/ starter folder, menu hiding, and release packaging."""

from __future__ import annotations

from pathlib import Path
import sys
import zipfile

from gradeflow.cli import _list_available_classes

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import package_release as pkg  # noqa: E402


def test_class_example_guides_exist_with_vietnamese_instructions() -> None:
    """Both HUONG_DAN.txt files exist under input/class_example/ with clear Vietnamese guidance."""
    root_guide = REPO_ROOT / "input" / "class_example" / "HUONG_DAN.txt"
    example_guide = REPO_ROOT / "input" / "class_example" / "output_example" / "HUONG_DAN.txt"
    assert root_guide.is_file()
    assert example_guide.is_file()

    root_text = root_guide.read_text(encoding="utf-8")
    example_text = example_guide.read_text(encoding="utf-8")
    assert "output_example" in root_text
    assert ".xlsx" in root_text
    assert "LOP1" in root_text
    assert "ĐVHT" in example_text
    assert ".xlsx" in example_text


def test_list_available_classes_excludes_class_example(tmp_path: Path) -> None:
    """_list_available_classes skips class_example so users cannot pick it by mistake."""
    (tmp_path / "input" / "class_example").mkdir(parents=True)
    (tmp_path / "input" / "class_example" / "sheet.xlsx").write_bytes(b"xlsx")
    (tmp_path / "input" / "LOP1").mkdir(parents=True)
    (tmp_path / "input" / "LOP1" / "sheet1.xlsx").write_bytes(b"xlsx")
    (tmp_path / "input" / "LOP2").mkdir(parents=True)
    (tmp_path / "input" / "LOP2" / "sheet2.xlsx").write_bytes(b"xlsx")

    assert _list_available_classes(tmp_path, "input") == ["LOP1", "LOP2"]


def test_package_release_includes_only_class_example_guides_and_blocks_real_data(tmp_path: Path) -> None:
    """Release archives include only the two class_example HUONG_DAN.txt files and never any student data."""
    root = tmp_path / "GradeFlow"
    (root / "input" / "class_example" / "output_example").mkdir(parents=True)
    (root / "input" / ".gitkeep").write_text("", encoding="utf-8")
    (root / "input" / "class_example" / "HUONG_DAN.txt").write_text("guide root", encoding="utf-8")
    (root / "input" / "class_example" / "output_example" / "HUONG_DAN.txt").write_text("guide example", encoding="utf-8")
    # Simulate accidental real files — must be excluded!
    (root / "input" / "class_example" / "secret.xlsx").write_bytes(b"fake")
    (root / "input" / "class_example" / "output_example" / "secret_sample.xlsx").write_bytes(b"fake")
    (root / "input" / "LOP1").mkdir(parents=True)
    (root / "input" / "LOP1" / "mona.xlsx").write_bytes(b"fake")
    (root / "output").mkdir(parents=True)
    (root / "output" / ".gitkeep").write_text("", encoding="utf-8")
    (root / "data").mkdir(parents=True)
    (root / "data" / ".gitkeep").write_text("", encoding="utf-8")
    (root / "pyproject.toml").write_text('[project]\nname="gradeflow"\nversion="0.1.0"\n', encoding="utf-8")
    (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (root / "gradeflow.bat").write_text("@echo off\r\n", encoding="utf-8")
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "gradeflow.ps1").write_text("Write-Host ok\r\n", encoding="utf-8")
    (root / "vendor" / "windows" / "fzf" / "x86_64").mkdir(parents=True)
    (root / "vendor" / "windows" / "gum" / "x86_64").mkdir(parents=True)
    (root / "vendor" / "versions.txt").write_text("fzf 0.75.0\n", encoding="utf-8")
    (root / "vendor" / "windows" / "fzf" / "x86_64" / "fzf.exe").write_bytes(b"mz")
    (root / "vendor" / "windows" / "gum" / "x86_64" / "gum.exe").write_bytes(b"mz")

    out_zip = pkg.package_release(
        root_dir=root,
        tag="v0.1.0",
        target_os="windows",
        arch="x86_64",
        output_path=tmp_path / "dist" / "gradeflow-windows.zip",
        require_git=False,
    )
    with zipfile.ZipFile(out_zip) as zf:
        names = set(zf.namelist())

    assert "GradeFlow-v0.1.0/input/class_example/HUONG_DAN.txt" in names
    assert "GradeFlow-v0.1.0/input/class_example/output_example/HUONG_DAN.txt" in names
    assert "GradeFlow-v0.1.0/input/class_example/secret.xlsx" not in names
    assert "GradeFlow-v0.1.0/input/class_example/output_example/secret_sample.xlsx" not in names
    assert "GradeFlow-v0.1.0/input/LOP1/mona.xlsx" not in names
