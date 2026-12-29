"""Failed-first tests for detecting unassigned DB courses at export time and redirecting to menu 7."""

from __future__ import annotations

from pathlib import Path
import shutil
from unittest.mock import patch

from openpyxl import Workbook
import pytest

from gradeflow.cli import handle_all, handle_export, main
from gradeflow.config import ClassConfig, CourseEntry, save_class_config, save_courses_catalog
from gradeflow.db import connect_database, initialize_schema, upsert_course
from gradeflow.errors import ExportError

REPO_ROOT = Path(__file__).resolve().parent.parent
SYSTEM_TEMPLATE = REPO_ROOT / "templates" / "output_template.xlsx"


def _create_score_sheet(file_path: Path, course_code: str, course_name: str, score: float = 8.0) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.cell(1, 1, "BẢNG ĐIỂM HỌC PHẦN")
    ws.cell(2, 1, f"HỌC PHẦN: {course_name}")
    ws.cell(3, 1, f"ĐỐI TƯỢNG: {course_code}.2526.TEST1")
    ws.cell(5, 1, "STT")
    ws.cell(5, 2, "Mã SV")
    ws.cell(5, 3, "Họ và tên")
    ws.cell(5, 4, "Ngày sinh")
    ws.cell(5, 5, "Tổ")
    ws.cell(5, 6, "Lớp")
    ws.cell(5, 7, "ĐIỂM HP")
    ws.cell(6, 1, 1)
    ws.cell(6, 2, "SV001")
    ws.cell(6, 3, "Nguyễn Văn An")
    ws.cell(6, 4, "01/01/2005")
    ws.cell(6, 5, "1")
    ws.cell(6, 6, "TEST1")
    ws.cell(6, 7, score)
    wb.save(file_path)
    return file_path


def _setup_workspace(
    tmp_path: Path,
    *,
    catalog: dict[str, CourseEntry],
    hk1: list[str],
    hk2: list[str],
    db_courses: list[tuple[str, str, float | None]] | None = None,
) -> Path:
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "templates").mkdir(parents=True)
    (tmp_path / "input" / "TEST1").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "config" / "rules.example.toml", tmp_path / "config" / "rules.toml")
    shutil.copy2(SYSTEM_TEMPLATE, tmp_path / "templates" / "output_template.xlsx")
    save_courses_catalog(tmp_path / "config" / "courses.toml", catalog)
    save_class_config(
        tmp_path / "config" / "classes" / "TEST1.toml",
        ClassConfig(class_key="TEST1", hk1=hk1, hk2=hk2),
    )

    if db_courses is not None:
        db_path = tmp_path / "data" / "TEST1" / "grades.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = connect_database(db_path)
        try:
            initialize_schema(conn)
            for code, name, credits in db_courses:
                upsert_course(conn, code, name, name, credits, "numeric", True)
            conn.commit()
        finally:
            conn.close()
    return tmp_path


def test_export_interactive_unassigned_course_warns_and_redirects_to_menu7(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Interactive export warns about newly added DB course missing from HK1/HK2 and redirects to menu 7."""
    ws = _setup_workspace(
        tmp_path,
        catalog={
            "MONA": CourseEntry("MONA", "MÔN HỌC A", "Môn A", credits=2.0),
            "MONB": CourseEntry("MONB", "MÔN HỌC B", "Môn B", credits=3.0),
        },
        hk1=["MONA"],
        hk2=[],
        db_courses=[("MONA", "MÔN HỌC A", 2.0), ("MONB", "MÔN HỌC B", 3.0)],
    )

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.handle_curriculum", return_value=0) as mock_curriculum,
    ):
        result = handle_export(class_key="TEST1", root_dir=ws, no_open=True)

    assert result is None
    mock_curriculum.assert_called_once_with(class_key="TEST1", root_dir=ws)
    out = capsys.readouterr().out
    assert "╔" in out
    assert "MONB" in out
    assert "Môn B" in out or "MÔN HỌC B" in out
    assert "học kỳ" in out.lower()
    assert not list((ws / "output").rglob("*.xlsx"))


def test_export_noninteractive_unassigned_course_raises_export_error(tmp_path: Path) -> None:
    """Non-interactive export raises ExportError citing unassigned course and curriculum CLI command."""
    ws = _setup_workspace(
        tmp_path,
        catalog={
            "MONA": CourseEntry("MONA", "MÔN HỌC A", "Môn A", credits=2.0),
            "MONB": CourseEntry("MONB", "MÔN HỌC B", "Môn B", credits=3.0),
        },
        hk1=["MONA"],
        hk2=[],
        db_courses=[("MONA", "MÔN HỌC A", 2.0), ("MONB", "MÔN HỌC B", 3.0)],
    )

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=False),
        patch("gradeflow.cli.handle_curriculum") as mock_curriculum,
    ):
        with pytest.raises(ExportError) as exc_info:
            handle_export(class_key="TEST1", root_dir=ws, no_open=True)

    mock_curriculum.assert_not_called()
    msg = str(exc_info.value)
    assert "MONB" in msg
    assert "gradeflow curriculum TEST1" in msg
    assert not list((ws / "output").rglob("*.xlsx"))


def test_all_interactive_redirects_to_menu7_after_import_and_returns_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """handle_all imports new course sheets, warns at export step, redirects to menu 7, and returns 0."""
    ws = _setup_workspace(
        tmp_path,
        catalog={
            "MONA": CourseEntry("MONA", "MÔN HỌC A", "Môn A", credits=2.0),
        },
        hk1=["MONA"],
        hk2=[],
    )
    _create_score_sheet(ws / "input" / "TEST1" / "MONA.xlsx", "MONA", "MÔN HỌC A", 8.0)
    _create_score_sheet(ws / "input" / "TEST1" / "MONB.xlsx", "MONB", "MÔN HỌC B", 7.5)

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.handle_curriculum", return_value=0) as mock_curriculum,
    ):
        rc = handle_all(class_key="TEST1", root_dir=ws, auto_yes=True, no_open=True)

    assert rc == 0
    mock_curriculum.assert_called_once_with(class_key="TEST1", root_dir=ws)
    out = capsys.readouterr().out
    assert "MONB" in out
    assert not list((ws / "output").rglob("*.xlsx"))


def test_all_noninteractive_stops_with_nonzero_on_unassigned_course(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Non-interactive 'gradeflow all TEST1' exits 1 when a newly imported course has no semester."""
    ws = _setup_workspace(
        tmp_path,
        catalog={
            "MONA": CourseEntry("MONA", "MÔN HỌC A", "Môn A", credits=2.0),
        },
        hk1=["MONA"],
        hk2=[],
    )
    _create_score_sheet(ws / "input" / "TEST1" / "MONA.xlsx", "MONA", "MÔN HỌC A", 8.0)
    _create_score_sheet(ws / "input" / "TEST1" / "MONB.xlsx", "MONB", "MÔN HỌC B", 7.5)

    monkeypatch.chdir(ws)
    with patch("gradeflow.cli.sys.stdin.isatty", return_value=False):
        rc = main(["all", "TEST1", "--yes", "--no-open"])

    assert rc == 1
    err = capsys.readouterr().err
    assert "MONB" in err
    assert "gradeflow curriculum TEST1" in err
    assert not list((ws / "output").rglob("*.xlsx"))


def test_export_ignores_unrelated_courses_only_in_global_catalog(tmp_path: Path) -> None:
    """Courses present only in global courses.toml (not in this class DB) do not trigger redirect."""
    ws = _setup_workspace(
        tmp_path,
        catalog={
            "MONA": CourseEntry("MONA", "MÔN HỌC A", "Môn A", credits=2.0),
            "OTHER01": CourseEntry("OTHER01", "MÔN LỚP KHÁC", "Môn khác", credits=3.0),
        },
        hk1=["MONA"],
        hk2=[],
        db_courses=[("MONA", "MÔN HỌC A", 2.0)],
    )

    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.handle_curriculum") as mock_curriculum,
    ):
        output_path = handle_export(class_key="TEST1", root_dir=ws, no_open=True)

    mock_curriculum.assert_not_called()
    assert output_path is not None and output_path.is_file()
