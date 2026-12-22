"""Failed-first tests for roster parsing (.xlsx, .xls, and .csv)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

from openpyxl import Workbook
import pytest

from gradeflow.errors import ParserError
from gradeflow.parsers.roster import parse_roster


def test_parse_roster_xlsx_with_shifted_header(tmp_path: Path) -> None:
    """Roster parser locates headers dynamically and preserves row ordering."""
    roster_path = tmp_path / "roster.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["DANH SÁCH SINH VIÊN"])
    ws.append([])
    ws.append(["STT", "Mã SV", "Họ và tên", "Ngày sinh", "Tổ", "Lớp"])
    ws.append([1, "SV001", "Nguyễn Văn An", "12/05/2008", "01", "XNTHK3"])
    ws.append([2, "SV002", "Trần Thị Bình", "23/08/2008", "02", "XNTHK3"])
    wb.save(roster_path)

    students = parse_roster(roster_path)
    assert len(students) == 2
    assert students[0].student_id == "SV001"
    assert students[0].dob == "2008-05-12"
    assert students[0].group_no == "01"
    assert students[1].student_id == "SV002"


def test_parse_roster_csv_utf8_bom(tmp_path: Path) -> None:
    """CSV roster with UTF-8 BOM preserves Vietnamese diacritics."""
    csv_path = tmp_path / "roster.csv"
    csv_path.write_text(
        "\ufeffMã SV,Họ tên,Ngày sinh,Tổ\nSV003,Lê Minh Châu,01/02/2008,03\n",
        encoding="utf-8",
    )
    students = parse_roster(csv_path)
    assert len(students) == 1
    assert students[0].full_name == "Lê Minh Châu"
    assert students[0].dob == "2008-02-01"
    assert students[0].group_no == "03"


def test_parse_roster_xls_via_xlrd(tmp_path: Path) -> None:
    """Legacy .xls roster files are parsed through xlrd."""
    xls_path = tmp_path / "roster.xls"
    xls_path.write_bytes(b"stub")

    fake_sheet = MagicMock()
    fake_sheet.nrows = 3
    fake_sheet.row_values.side_effect = [
        ["DANH SÁCH"],
        ["Mã SV", "Họ và tên", "Ngày sinh", "Tổ"],
        ["SV010", "Phạm Gia Huy", "15/03/2008", "04"],
    ]
    fake_book = MagicMock()
    fake_book.sheet_by_index.return_value = fake_sheet

    with patch("gradeflow.parsers.roster.xlrd.open_workbook", return_value=fake_book):
        students = parse_roster(xls_path)

    assert len(students) == 1
    assert students[0].student_id == "SV010"
    assert students[0].group_no == "04"


def test_parse_roster_unsupported_extension(tmp_path: Path) -> None:
    """Unsupported roster extension raises ParserError in Vietnamese."""
    bad_path = tmp_path / "roster.txt"
    bad_path.write_text("SV001", encoding="utf-8")

    with pytest.raises(ParserError) as exc_info:
        parse_roster(bad_path)
    assert ".txt" in str(exc_info.value)
