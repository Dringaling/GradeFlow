"""Reusable clean-install sandbox helper for release and regression tests."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
import shutil
import tempfile

from gradeflow.cli import EXAMPLE_CLASS_DIR_NAME
from gradeflow.config import ensure_local_configs
from gradeflow.parsers import is_temp_office_file


def discover_real_input_classes(input_dir: Path) -> list[str]:
    """Return sorted real class folder names under input_dir containing at least one score sheet .xlsx.

    Excludes hidden directories (starting with '.'), `class_example`, temp Office lock files, and roster.xlsx.
    """
    if not input_dir.is_dir():
        return []
    classes: list[str] = []
    for entry in sorted(input_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.name.startswith(".") or entry.name == EXAMPLE_CLASS_DIR_NAME:
            continue
        has_xlsx = any(
            p.is_file()
            and p.suffix.lower() == ".xlsx"
            and not is_temp_office_file(p)
            and p.name.lower() != "roster.xlsx"
            for p in entry.iterdir()
        )
        if has_xlsx:
            classes.append(entry.name)
    return classes


def _copy_class_input_dir(src_dir: Path, dst_dir: Path) -> None:
    """Recursively copy a class input folder while skipping Office temporary lock files."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    for item in sorted(src_dir.iterdir(), key=lambda p: p.name):
        if item.is_dir():
            _copy_class_input_dir(item, dst_dir / item.name)
        elif item.is_file() and not is_temp_office_file(item):
            shutil.copy2(item, dst_dir / item.name)


@contextmanager
def clean_install_sandbox(
    source_root: Path,
    *,
    class_keys: Sequence[str] | None = None,
) -> Iterator[Path]:
    """Create an isolated clean-install GradeFlow workspace and always remove it on exit.

    Only copies files shipped in a clean release archive (`*.example.toml`, `templates/`),
    runs `ensure_local_configs`, and copies the requested real `input/<class_key>/` folders.
    Local dev `config/*.toml`, `config/classes/<class>.toml`, `data/`, and `output/` never leak.
    """
    temp_dir = Path(tempfile.mkdtemp(prefix="gradeflow-clean-sandbox-"))
    try:
        (temp_dir / "config" / "classes").mkdir(parents=True, exist_ok=True)
        (temp_dir / "templates").mkdir(parents=True, exist_ok=True)
        for runtime_dir in ("input", "output", "data"):
            (temp_dir / runtime_dir).mkdir(parents=True, exist_ok=True)
            (temp_dir / runtime_dir / ".gitkeep").write_text("", encoding="utf-8")

        for rel_file in (
            Path("config") / "rules.example.toml",
            Path("config") / "courses.example.toml",
            Path("config") / "classes" / "example.toml",
            Path("templates") / "output_template.xlsx",
        ):
            src_file = source_root / rel_file
            if src_file.is_file():
                dst_file = temp_dir / rel_file
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)

        ensure_local_configs(temp_dir)

        src_input = source_root / "input"
        selected_classes = (
            list(class_keys)
            if class_keys is not None
            else discover_real_input_classes(src_input)
        )
        for class_key in selected_classes:
            src_cls = src_input / class_key
            if src_cls.is_dir():
                _copy_class_input_dir(src_cls, temp_dir / "input" / class_key)

        yield temp_dir
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
