"""Failed-first tests for output_example credit extraction and conflict detection."""

from pathlib import Path

from openpyxl import Workbook
import pytest

from gradeflow.config import CourseEntry
from gradeflow.errors import ParserError
from gradeflow.parsers.output_example import (
    detect_credit_conflicts,
    extract_example_credits,
    match_course_code,
)


def _create_example_workbook(file_path: Path, credit_row_offset: int = 2) -> Path:
    """Create a synthetic output_example workbook with merged 2-column course headers."""
    wb = Workbook()
    ws = wb.active
    ws.title = "TongHop"

    header_row = 3
    ws.cell(header_row, 1, "STT")
    ws.cell(header_row, 2, "Mã SV")
    ws.cell(header_row, 3, "Họ và tên")
    ws.cell(header_row, 4, "Sinh học\nvà Di truyền")
    ws.merge_cells(start_row=header_row, start_column=4, end_row=header_row, end_column=5)
    ws.cell(header_row, 6, "GDTC I,II")
    ws.merge_cells(start_row=header_row, start_column=6, end_row=header_row, end_column=7)
    ws.cell(header_row, 8, "TBC Kỳ 1")

    credit_row = header_row + credit_row_offset
    ws.cell(credit_row, 3, "Số ĐVHT")
    ws.cell(credit_row, 5, 3)  # right column of GENB03 pair
    # GDTC pair left blank -> None

    wb.save(file_path)
    return file_path


def test_extract_example_credits_dynamic_row_and_right_column(tmp_path: Path) -> None:
    """Parser locates the ĐVHT row dynamically and reads right-column positive values."""
    example_path = _create_example_workbook(tmp_path / "example.xlsx", credit_row_offset=3)
    entries = extract_example_credits(example_path)
    assert len(entries) == 2
    assert entries[0].credits == 3.0
    assert entries[1].credits is None


def test_match_course_code_normalizes_newlines_ampersand_and_accents() -> None:
    """Name matching handles newlines, '&' vs 'và', and diacritics."""
    catalog = {
        "GENB03": CourseEntry(
            course_code="GENB03",
            official_name="SINH HỌC VÀ DI TRUYỀN",
            display_name="Sinh học & Di truyền",
            aliases=["Sinh học và di truyền"],
            credits=3.0,
            score_type="numeric",
            is_gpa_counted=True,
        ),
        "GDTC12": CourseEntry(
            course_code="GDTC12",
            official_name="GIÁO DỤC THỂ CHẤT I,II",
            display_name="GDTC I,II",
            aliases=["GDTC"],
            credits=None,
            score_type="pass_fail",
            is_gpa_counted=False,
        ),
    }
    assert match_course_code("Sinh học\nvà Di truyền", catalog) == ["GENB03"]
    assert match_course_code("Sinh học & Di truyền", catalog) == ["GENB03"]
    assert match_course_code("GDTC", catalog) == ["GDTC12"]


def test_detect_credit_conflicts(tmp_path: Path) -> None:
    """Mismatch between example credits and courses.toml emits a CreditConflict."""
    example_path = _create_example_workbook(tmp_path / "example.xlsx")
    entries = extract_example_credits(example_path)
    catalog = {
        "GENB03": CourseEntry(
            course_code="GENB03",
            official_name="SINH HỌC VÀ DI TRUYỀN",
            display_name="Sinh học & Di truyền",
            aliases=[],
            credits=2.0,  # differs from 3.0 in example
            score_type="numeric",
            is_gpa_counted=True,
        ),
    }
    conflicts = detect_credit_conflicts(entries, catalog)
    assert len(conflicts) == 1
    assert conflicts[0].course_code == "GENB03"
    assert conflicts[0].example_credits == 3.0
    assert conflicts[0].catalog_credits == 2.0


def test_missing_credit_row_or_merges_raises_vietnamese_error(tmp_path: Path) -> None:
    """Example workbook missing ĐVHT row raises ParserError mentioning filename."""
    bad_path = tmp_path / "no_credits.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Mã SV", "Họ và tên"])
    ws.append(["SV001", "Nguyễn Văn An"])
    wb.save(bad_path)

    with pytest.raises(ParserError) as exc_info:
        extract_example_credits(bad_path)
    assert "no_credits.xlsx" in str(exc_info.value)
