"""Failed-first tests for strict output_example template validation and fallback to system template."""

from __future__ import annotations

from pathlib import Path
import shutil
from unittest.mock import patch

from openpyxl import Workbook
import pytest

from gradeflow.cli import handle_all, handle_extract_example
from gradeflow.config import ClassConfig, CourseEntry, save_class_config, save_courses_catalog
from gradeflow.errors import ParserError
from gradeflow.parsers.output_example import validate_example_against_template

REPO_ROOT = Path(__file__).resolve().parent.parent
SYSTEM_TEMPLATE = REPO_ROOT / "templates" / "output_template.xlsx"


def _build_matching_example(
    file_path: Path,
    *,
    header_row: int = 4,
    credit_row: int = 5,
    base_headers: tuple[str, ...] = ("TT", "Mã SV", "Họ và tên", "Tổ", "Lớp", "Ngày sinh"),
    course_start_col: int = 7,
    course_name: str = "Sinh học\nvà Di truyền",
    credits: int | float = 3,
) -> Path:
    """Create a synthetic output_example workbook with configurable row/column positions."""
    wb = Workbook()
    ws = wb.active
    ws.title = "TongHop"

    for idx, label in enumerate(base_headers, start=1):
        ws.cell(header_row, idx, label)
    ws.cell(header_row, course_start_col, course_name)
    ws.merge_cells(
        start_row=header_row,
        start_column=course_start_col,
        end_row=header_row,
        end_column=course_start_col + 1,
    )
    ws.cell(header_row, course_start_col + 2, "TBC Kỳ 1")

    ws.cell(credit_row, 3, "Số ĐVHT")
    ws.cell(credit_row, course_start_col + 1, credits)

    wb.save(file_path)
    return file_path


def _create_minimal_score_sheet(file_path: Path) -> Path:
    """Create a minimal valid numeric score sheet for handle_all integration tests."""
    wb = Workbook()
    ws = wb.active
    ws.cell(1, 1, "BẢNG ĐIỂM HỌC PHẦN")
    ws.cell(2, 1, "HỌC PHẦN: TOÁN CAO CẤP")
    ws.cell(3, 1, "ĐỐI TƯỢNG: MATH01_2025_TEST1")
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
    ws.cell(6, 7, 8.5)
    wb.save(file_path)
    return file_path


def _setup_workspace(tmp_path: Path) -> Path:
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "templates").mkdir(parents=True)
    (tmp_path / "input" / "TEST1" / "output_example").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "config" / "rules.example.toml", tmp_path / "config" / "rules.toml")
    shutil.copy2(SYSTEM_TEMPLATE, tmp_path / "templates" / "output_template.xlsx")
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "MATH01": CourseEntry(
                course_code="MATH01",
                official_name="TOÁN CAO CẤP",
                display_name="Toán cao cấp",
                credits=2.0,
                score_type="numeric",
                is_gpa_counted=True,
            )
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "TEST1.toml",
        ClassConfig(class_key="TEST1", hk1=["MATH01"], hk2=[]),
    )
    return tmp_path


def test_validate_example_against_template_accepts_matching_layout(tmp_path: Path) -> None:
    """Matching row 4 header, row 5 ĐVHT, A-F labels, and G+ course merges passes validation."""
    example_path = _build_matching_example(tmp_path / "valid.xlsx")
    entries = validate_example_against_template(example_path, SYSTEM_TEMPLATE)
    assert len(entries) == 1
    assert entries[0].credits == 3.0
    assert entries[0].col_left == 7
    assert entries[0].col_right == 8


def test_validate_example_against_template_rejects_wrong_header_row(tmp_path: Path) -> None:
    """Header row 3 instead of template row 4 raises ParserError explaining the row mismatch."""
    example_path = _build_matching_example(tmp_path / "bad_header_row.xlsx", header_row=3, credit_row=4)
    with pytest.raises(ParserError) as exc_info:
        validate_example_against_template(example_path, SYSTEM_TEMPLATE)
    msg = str(exc_info.value).lower()
    assert "hàng" in msg and "4" in msg


def test_validate_example_against_template_rejects_wrong_credit_row(tmp_path: Path) -> None:
    """ĐVHT row 6 instead of template row 5 raises ParserError explaining the credit row mismatch."""
    example_path = _build_matching_example(tmp_path / "bad_credit_row.xlsx", header_row=4, credit_row=6)
    with pytest.raises(ParserError) as exc_info:
        validate_example_against_template(example_path, SYSTEM_TEMPLATE)
    msg = str(exc_info.value).lower()
    assert "hàng" in msg and "5" in msg


def test_validate_example_against_template_rejects_wrong_base_columns(tmp_path: Path) -> None:
    """Altered A-F base column header raises ParserError mentioning column mismatch."""
    bad_headers = ("TT", "Mã SV", "Họ và tên", "Nhóm sai", "Lớp", "Ngày sinh")
    example_path = _build_matching_example(tmp_path / "bad_cols.xlsx", base_headers=bad_headers)
    with pytest.raises(ParserError) as exc_info:
        validate_example_against_template(example_path, SYSTEM_TEMPLATE)
    msg = str(exc_info.value).lower()
    assert "cột" in msg and "d" in msg


def test_validate_example_against_template_rejects_course_merge_before_col_g(tmp_path: Path) -> None:
    """Course merged cells starting before column G (col 7) raises ParserError."""
    example_path = _build_matching_example(
        tmp_path / "early_merge.xlsx",
        base_headers=("TT", "Mã SV", "Họ và tên", "Tổ", "Lớp"),
        course_start_col=6,
    )
    with pytest.raises(ParserError) as exc_info:
        validate_example_against_template(example_path, SYSTEM_TEMPLATE)
    msg = str(exc_info.value).lower()
    assert "cột" in msg or "g" in msg


def test_handle_extract_example_skips_corrupt_or_mismatched_file_and_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Corrupt or mismatched output_example returns 0 with a prominent skip/fallback notice box."""
    ws = _setup_workspace(tmp_path)
    bad_file = ws / "input" / "TEST1" / "output_example" / "broken.xlsx"
    bad_file.write_bytes(b"not-a-valid-xlsx")

    rc = handle_extract_example(class_key="TEST1", root_dir=ws)
    assert rc == 0
    out = capsys.readouterr().out
    assert "╔" in out
    assert "bỏ qua" in out.lower()
    assert "mẫu sẵn có của hệ thống" in out.lower()

    bad_file.unlink()
    _build_matching_example(
        ws / "input" / "TEST1" / "output_example" / "wrong_row.xlsx",
        header_row=3,
        credit_row=4,
    )
    rc2 = handle_extract_example(class_key="TEST1", root_dir=ws)
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert "╔" in out2
    assert "bỏ qua" in out2.lower()
    assert "mẫu sẵn có của hệ thống" in out2.lower()


def test_handle_all_continues_export_when_output_example_invalid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """handle_all skips invalid output_example, prints fallback warning, and exports using system template."""
    ws = _setup_workspace(tmp_path)
    _create_minimal_score_sheet(ws / "input" / "TEST1" / "MATH01.xlsx")
    _build_matching_example(
        ws / "input" / "TEST1" / "output_example" / "wrong_layout.xlsx",
        header_row=3,
        credit_row=4,
    )

    with patch("gradeflow.cli.sys.stdin.isatty", return_value=False):
        rc = handle_all(class_key="TEST1", root_dir=ws, auto_yes=True, no_open=True)

    assert rc == 0
    out = capsys.readouterr().out
    assert "bỏ qua" in out.lower()
    assert "mẫu sẵn có của hệ thống" in out.lower()
    exported_files = list((ws / "output" / "TEST1").glob("*.xlsx"))
    assert len(exported_files) == 1
