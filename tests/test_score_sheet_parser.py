"""Failed-first tests for the dynamic score sheet parser."""

from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
import pytest

from gradeflow.errors import ParserError
from gradeflow.parsers import is_temp_office_file
from gradeflow.parsers.score_sheet import parse_object_code, parse_score_sheet
from tests.fixtures.score_sheet_factory import (
    create_numeric_score_sheet,
    create_pass_fail_score_sheet,
)


def test_temp_office_file_detection() -> None:
    """Lock files starting with ~$ or .~ are skipped."""
    assert is_temp_office_file(Path(".~BangdiemXNK2TH.xlsx"))
    assert is_temp_office_file(Path("~$BangDiemLopHP_GENB03.xlsx"))
    assert not is_temp_office_file(Path("BangDiemLopHP_GENB03.xlsx"))


def test_parse_object_code_variable_suffixes() -> None:
    """Only the first 3 dot segments are parsed; any suffix stays verbatim in extra_tags."""
    assert parse_object_code("GENB03.2627.XNTHK3.TH.T81T82") == (
        "GENB03",
        "2627",
        "XNTHK3",
        "TH.T81T82",
    )
    assert parse_object_code("PHYL00.2627.XNTHK3.HATHK1.LT") == (
        "PHYL00",
        "2627",
        "XNTHK3",
        "HATHK1.LT",
    )
    assert parse_object_code("MATH01.2627.XNTHK3") == (
        "MATH01",
        "2627",
        "XNTHK3",
        None,
    )


def test_parse_numeric_text_scores_and_special_codes(tmp_path: Path) -> None:
    """Text numbers ('6.7', '6,7', '81') normalize to Decimal and K/VT/CT never crash."""
    sheet_path = create_numeric_score_sheet(
        tmp_path / "BangDiemLopHP_GENB03.xlsx",
        rows=[
            (1, "SV001", "Nguyễn Văn An", "6.7", "C", ""),
            (2, "SV002", "Trần Thị Bình", "6,7", "C", ""),
            (3, "SV003", "Lê Văn Cường", "81", "A", ""),
            (4, "SV004", "Phạm Thị Dung", "K", "", "Hoãn thi"),
            (5, "SV005", "Hoàng Văn Em", "VT", "", "Vắng thi"),
            (6, "SV006", "Nguyễn Văn An", "7.5", "B", ""),  # duplicate name, distinct ID
        ],
    )
    parsed = parse_score_sheet(sheet_path)
    assert parsed.course_code == "GENB03"
    assert parsed.academic_year == "2627"
    assert parsed.class_code == "XNTHK3"
    assert parsed.extra_tags == "TH.T81T82"
    assert parsed.exam_date == "2026-10-24"
    assert parsed.attempt_no == 1
    assert parsed.system_calc_at == "25/10/2026 08:30"
    assert parsed.exported_at == "26/10/2026 09:00"
    assert len(parsed.records) == 6

    by_id = {rec.student_id: rec for rec in parsed.records}
    assert by_id["SV001"].score_hp == Decimal("6.7")
    assert by_id["SV001"].score_raw_text == "6.7"
    assert by_id["SV002"].score_hp == Decimal("6.7")
    assert by_id["SV002"].score_raw_text == "6,7"
    assert by_id["SV003"].score_hp == Decimal("81")
    assert by_id["SV004"].score_hp is None
    assert by_id["SV004"].status == "special_k"
    assert by_id["SV005"].score_hp is None
    assert by_id["SV005"].status == "absent"
    assert by_id["SV006"].score_hp == Decimal("7.5")


def test_parse_pass_fail_uses_xep_loai_column(tmp_path: Path) -> None:
    """Pass/fail courses read Đ/KĐ from XẾP LOẠI with no ĐIỂM HP column required."""
    sheet_path = create_pass_fail_score_sheet(tmp_path / "GDTC12.xlsx")
    parsed = parse_score_sheet(sheet_path)
    assert parsed.score_type == "pass_fail"
    by_id = {rec.student_id: rec for rec in parsed.records}
    assert by_id["SV001"].status == "pass_dk"
    assert by_id["SV001"].score_hp is None
    assert by_id["SV002"].status == "fail_dk"


def test_optional_component_formula_cross_check_warns_on_mismatch(tmp_path: Path) -> None:
    """Optional CK/TH columns emit a Vietnamese warning when weighted score disagrees."""
    sheet_path = create_numeric_score_sheet(
        tmp_path / "GENB03_comp.xlsx",
        include_components=True,
        rows=[
            (1, "SV001", "Nguyễn Văn An", "6.0", "8.0", "6.5", "C", ""),  # exact: 6.5
            (2, "SV002", "Trần Thị Bình", "6.0", "8.0", "7.0", "B", ""),  # mismatch: expected 6.5
        ],
    )
    parsed = parse_score_sheet(sheet_path, verify_component_formula=True)
    assert len(parsed.warnings) == 1
    assert parsed.warnings[0].student_id == "SV002"
    assert parsed.warnings[0].issue_code == "formula_mismatch"
    assert "ĐIỂM HP=7.0" in parsed.warnings[0].message_vi


def test_missing_student_header_raises_vietnamese_parser_error(tmp_path: Path) -> None:
    """Workbook lacking a MÃ SV header raises ParserError mentioning the filename."""
    bad_path = tmp_path / "bad_sheet.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["BẢNG KHÔNG HỢP LỆ"])
    ws.append(["Không có cột mã sinh viên"])
    wb.save(bad_path)

    with pytest.raises(ParserError) as exc_info:
        parse_score_sheet(bad_path)
    assert "bad_sheet.xlsx" in str(exc_info.value)
