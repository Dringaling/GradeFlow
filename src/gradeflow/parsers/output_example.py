"""Extractor for course credit values (Số ĐVHT) from output_example workbooks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from openpyxl import load_workbook

from gradeflow.config import CourseEntry
from gradeflow.errors import ParserError
from gradeflow.messages import parser as parser_messages
from gradeflow.parsers import clean_cell_text, normalize_match_key

DEFAULT_CREDIT_LABEL_REGEX = r"(?i)(đvht|đvhp|tín\s*chỉ)"


@dataclass(frozen=True)
class ExampleCourseCredit:
    """Extracted course header label and optional positive credit value."""

    raw_name: str
    normalized_name: str
    credits: float | None
    col_left: int
    col_right: int


@dataclass(frozen=True)
class CreditConflict:
    """Mismatch between credits extracted from output_example and courses.toml."""

    course_code: str
    example_name: str
    example_credits: float
    catalog_credits: float


def _parse_positive_credit(raw_value: object) -> float | None:
    """Parse a positive numeric credit cell, returning None when blank or non-positive."""
    if raw_value is None or isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, (int, float)):
        return float(raw_value) if raw_value > 0 else None
    text = clean_cell_text(raw_value).replace(",", ".")
    if not text:
        return None
    try:
        numeric = float(text)
    except ValueError:
        return None
    return numeric if numeric > 0 else None


def extract_example_credits(
    file_path: Path,
    *,
    credit_label_regex: str = DEFAULT_CREDIT_LABEL_REGEX,
) -> list[ExampleCourseCredit]:
    """Extract course names and Số ĐVHT values from an output_example workbook.

    Input:
        file_path: Path to an .xlsx reference summary workbook.
        credit_label_regex: Regex matching the ĐVHT/ĐVHP/Tín chỉ row label.
    Output:
        List of ExampleCourseCredit entries. Never reads student grade rows.
    """
    if not file_path.exists():
        raise ParserError(parser_messages.FILE_NOT_FOUND.format(path=file_path))

    try:
        workbook = load_workbook(file_path, data_only=True)
    except Exception as exc:
        raise ParserError(
            parser_messages.UNREADABLE_WORKBOOK.format(path=file_path, detail=str(exc))
        ) from exc

    try:
        sheet = workbook.active
        header_row: int | None = None
        for row_idx in range(1, min(sheet.max_row, 30) + 1):
            row_keys = [
                normalize_match_key(sheet.cell(row_idx, col_idx).value)
                for col_idx in range(1, min(sheet.max_column, 30) + 1)
            ]
            if any(k in ("ma sv", "masv") for k in row_keys) and any("ho va ten" in k or k == "ho ten" for k in row_keys):
                header_row = row_idx
                break

        if header_row is None:
            raise ParserError(parser_messages.MISSING_STUDENT_HEADER.format(file_name=file_path.name))

        # Locate the ĐVHT label row within 3 rows below the student header.
        credit_regex = re.compile(credit_label_regex)
        credit_row: int | None = None
        for candidate_row in range(header_row + 1, min(sheet.max_row, header_row + 3) + 1):
            for col_idx in range(1, min(sheet.max_column, 15) + 1):
                cell_text = clean_cell_text(sheet.cell(candidate_row, col_idx).value)
                if cell_text and credit_regex.search(cell_text):
                    credit_row = candidate_row
                    break
            if credit_row is not None:
                break

        if credit_row is None:
            raise ParserError(parser_messages.MISSING_CREDIT_ROW.format(file_name=file_path.name))

        # Find consecutive 2-column merged course headers on the header row.
        stop_col = sheet.max_column + 1
        for col_idx in range(1, sheet.max_column + 1):
            key = normalize_match_key(sheet.cell(header_row, col_idx).value)
            if key.startswith("tbc") or "ca nam" in key:
                stop_col = min(stop_col, col_idx)

        merged_pairs = sorted(
            (
                (rng.min_col, rng.max_col)
                for rng in sheet.merged_cells.ranges
                if rng.min_row == header_row
                and rng.max_row == header_row
                and (rng.max_col - rng.min_col + 1) == 2
                and rng.max_col < stop_col
            ),
            key=lambda pair: pair[0],
        )
        if not merged_pairs:
            raise ParserError(parser_messages.MISSING_COURSE_MERGES.format(file_name=file_path.name))

        results: list[ExampleCourseCredit] = []
        for col_left, col_right in merged_pairs:
            raw_name = clean_cell_text(sheet.cell(header_row, col_left).value)
            if not raw_name:
                continue
            # Prefer right column (where ĐVHT sits for SUMPRODUCT compatibility).
            credit_value = _parse_positive_credit(sheet.cell(credit_row, col_right).value)
            if credit_value is None:
                credit_value = _parse_positive_credit(sheet.cell(credit_row, col_left).value)
            results.append(
                ExampleCourseCredit(
                    raw_name=raw_name,
                    normalized_name=normalize_match_key(raw_name),
                    credits=credit_value,
                    col_left=col_left,
                    col_right=col_right,
                )
            )
        return results
    finally:
        workbook.close()


def match_course_code(raw_name: str, catalog: dict[str, CourseEntry]) -> list[str]:
    """Find matching course codes in courses.toml using normalized Vietnamese text.

    Input:
        raw_name: Course header text extracted from output_example.
        catalog: Dictionary of course_code -> CourseEntry.
    Output:
        List of matching course codes (empty if unmatched, >1 if ambiguous).
    """
    target_key = normalize_match_key(raw_name)
    if not target_key:
        return []
    matches: list[str] = []
    for course_code, entry in catalog.items():
        candidate_names = [entry.official_name, entry.display_name, *entry.aliases]
        if any(normalize_match_key(name) == target_key for name in candidate_names):
            matches.append(course_code)
    return matches


def detect_credit_conflicts(
    example_entries: list[ExampleCourseCredit],
    catalog: dict[str, CourseEntry],
) -> list[CreditConflict]:
    """Return all courses where output_example credits differ from courses.toml.

    Input:
        example_entries: Extracted ExampleCourseCredit entries.
        catalog: Loaded CourseEntry catalog.
    Output:
        List of CreditConflict records for user resolution via fzf/gum.
    """
    conflicts: list[CreditConflict] = []
    for item in example_entries:
        if item.credits is None:
            continue
        matched = match_course_code(item.raw_name, catalog)
        if len(matched) != 1:
            continue
        code = matched[0]
        catalog_credits = catalog[code].credits
        if catalog_credits is not None and catalog_credits != item.credits:
            conflicts.append(
                CreditConflict(
                    course_code=code,
                    example_name=item.raw_name,
                    example_credits=item.credits,
                    catalog_credits=catalog_credits,
                )
            )
    return conflicts
