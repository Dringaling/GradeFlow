"""Parser for optional class roster files (.xlsx, .xls, and .csv)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook
import xlrd

from gradeflow.errors import ParserError
from gradeflow.messages import parser as parser_messages
from gradeflow.parsers import clean_cell_text, normalize_match_key, parse_date_to_iso


@dataclass(frozen=True)
class RosterStudent:
    """Authoritative demographic record for one student from roster."""

    student_id: str
    full_name: str
    dob: str | None = None
    group_no: str | None = None
    class_label: str | None = None
    cohort: str | None = None


def _read_rows_xlsx(file_path: Path) -> list[list[object]]:
    """Read all rows from the first sheet of an .xlsx roster workbook."""
    workbook = load_workbook(file_path, data_only=True, read_only=True)
    try:
        sheet = workbook.active
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()


def _read_rows_xls(file_path: Path) -> list[list[object]]:
    """Read all rows from the first sheet of a legacy .xls roster workbook."""
    workbook = xlrd.open_workbook(str(file_path))
    sheet = workbook.sheet_by_index(0)
    return [list(sheet.row_values(row_idx)) for row_idx in range(sheet.nrows)]


def _read_rows_csv(file_path: Path) -> list[list[object]]:
    """Read all rows from a UTF-8 (with optional BOM) CSV roster file."""
    with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [list(row) for row in csv.reader(handle)]


def _detect_roster_columns(header_cells: list[str]) -> dict[str, int | None]:
    """Map roster header labels to canonical field indices."""
    col_map: dict[str, int | None] = {
        "student_id": None,
        "full_name": None,
        "dob": None,
        "group_no": None,
        "class_label": None,
        "cohort": None,
    }
    for idx, raw_text in enumerate(header_cells):
        norm = normalize_match_key(raw_text)
        if not norm:
            continue
        if col_map["student_id"] is None and norm in ("ma sv", "masv", "ma sinh vien"):
            col_map["student_id"] = idx
        elif col_map["full_name"] is None and ("ho va ten" in norm or norm == "ho ten"):
            col_map["full_name"] = idx
        elif col_map["dob"] is None and ("ngay sinh" in norm or norm == "dob"):
            col_map["dob"] = idx
        elif col_map["group_no"] is None and norm in ("to", "nhom", "group"):
            col_map["group_no"] = idx
        elif col_map["class_label"] is None and norm == "lop":
            col_map["class_label"] = idx
        elif col_map["cohort"] is None and norm in ("khoa", "cohort"):
            col_map["cohort"] = idx
    return col_map


def parse_roster(file_path: Path) -> list[RosterStudent]:
    """Parse a class roster from .xlsx, .xls, or .csv without hardcoded header rows.

    Input:
        file_path: Path to roster workbook or CSV file.
    Output:
        Ordered list of RosterStudent entries.
    """
    if not file_path.exists():
        raise ParserError(parser_messages.FILE_NOT_FOUND.format(path=file_path))

    suffix = file_path.suffix.lower()
    try:
        if suffix == ".xlsx":
            all_rows = _read_rows_xlsx(file_path)
        elif suffix == ".xls":
            all_rows = _read_rows_xls(file_path)
        elif suffix == ".csv":
            all_rows = _read_rows_csv(file_path)
        else:
            raise ParserError(
                parser_messages.UNSUPPORTED_ROSTER_EXT.format(ext=suffix, file_name=file_path.name)
            )
    except ParserError:
        raise
    except Exception as exc:
        raise ParserError(
            parser_messages.UNREADABLE_WORKBOOK.format(path=file_path, detail=str(exc))
        ) from exc

    header_idx: int | None = None
    col_map: dict[str, int | None] = {}
    for row_idx, row_values in enumerate(all_rows):
        header_texts = [clean_cell_text(val) for val in row_values]
        candidate_map = _detect_roster_columns(header_texts)
        if candidate_map["student_id"] is not None:
            header_idx = row_idx
            col_map = candidate_map
            break

    if header_idx is None or col_map["student_id"] is None:
        raise ParserError(parser_messages.MISSING_ROSTER_HEADER.format(file_name=file_path.name))

    def _cell(row_values: list[object], key: str) -> str | None:
        col_idx = col_map[key]
        if col_idx is None or col_idx >= len(row_values):
            return None
        cleaned = clean_cell_text(row_values[col_idx])
        return cleaned or None

    students: list[RosterStudent] = []
    for row_values in all_rows[header_idx + 1 :]:
        student_id = _cell(row_values, "student_id")
        if not student_id:
            continue
        dob_idx = col_map["dob"]
        raw_dob = row_values[dob_idx] if dob_idx is not None and dob_idx < len(row_values) else None
        students.append(
            RosterStudent(
                student_id=student_id,
                full_name=_cell(row_values, "full_name") or student_id,
                dob=parse_date_to_iso(raw_dob),
                group_no=_cell(row_values, "group_no"),
                class_label=_cell(row_values, "class_label"),
                cohort=_cell(row_values, "cohort"),
            )
        )
    return students
