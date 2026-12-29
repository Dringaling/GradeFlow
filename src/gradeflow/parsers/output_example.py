"""Extractor for course credit values (Số ĐVHT) from output_example workbooks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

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


def _locate_header_and_credit_rows(
    sheet,
    *,
    file_name: str,
    credit_label_regex: str,
) -> tuple[int, int]:
    """Locate the student header row and ĐVHT credit row on a worksheet."""
    header_row: int | None = None
    for row_idx in range(1, min(sheet.max_row, 30) + 1):
        row_keys = [
            normalize_match_key(sheet.cell(row_idx, col_idx).value)
            for col_idx in range(1, min(sheet.max_column, 30) + 1)
        ]
        if any(k in ("ma sv", "masv") for k in row_keys) and any(
            "ho va ten" in k or k == "ho ten" for k in row_keys
        ):
            header_row = row_idx
            break

    if header_row is None:
        raise ParserError(parser_messages.MISSING_STUDENT_HEADER.format(file_name=file_name))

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
        raise ParserError(parser_messages.MISSING_CREDIT_ROW.format(file_name=file_name))

    return header_row, credit_row


def _find_merged_course_pairs(sheet, header_row: int) -> list[tuple[int, int]]:
    """Return sorted 2-column merged course header ranges on header_row before TBC/cả năm."""
    stop_col = sheet.max_column + 1
    for col_idx in range(1, sheet.max_column + 1):
        key = normalize_match_key(sheet.cell(header_row, col_idx).value)
        if key.startswith("tbc") or "ca nam" in key:
            stop_col = min(stop_col, col_idx)

    return sorted(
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


def validate_example_against_template(
    file_path: Path,
    template_path: Path,
    *,
    credit_label_regex: str = DEFAULT_CREDIT_LABEL_REGEX,
) -> list[ExampleCourseCredit]:
    """Validate an output_example workbook strictly against the system template layout.

    Verifies header row, ĐVHT row, A-F base column headers, and that merged 2-column
    course headers start at or after the template's first course column (col G / 7).
    Raises ParserError in Vietnamese on any readability or structural mismatch.
    """
    if not file_path.exists():
        raise ParserError(parser_messages.FILE_NOT_FOUND.format(path=file_path))

    try:
        tpl_wb = load_workbook(template_path, data_only=True)
    except Exception as exc:
        raise ParserError(
            parser_messages.UNREADABLE_WORKBOOK.format(path=template_path, detail=str(exc))
        ) from exc

    try:
        tpl_sheet = tpl_wb.active
        tpl_header_row, tpl_credit_row = _locate_header_and_credit_rows(
            tpl_sheet,
            file_name=template_path.name,
            credit_label_regex=credit_label_regex,
        )
        tpl_pairs = _find_merged_course_pairs(tpl_sheet, tpl_header_row)
        tpl_course_start_col = tpl_pairs[0][0] if tpl_pairs else 7
        tpl_base_headers = [
            clean_cell_text(tpl_sheet.cell(tpl_header_row, col_idx).value)
            for col_idx in range(1, tpl_course_start_col)
        ]
    finally:
        tpl_wb.close()

    try:
        ex_wb = load_workbook(file_path, data_only=True)
    except Exception as exc:
        raise ParserError(
            parser_messages.UNREADABLE_WORKBOOK.format(path=file_path, detail=str(exc))
        ) from exc

    try:
        ex_sheet = ex_wb.active
        ex_header_row, ex_credit_row = _locate_header_and_credit_rows(
            ex_sheet,
            file_name=file_path.name,
            credit_label_regex=credit_label_regex,
        )
        if ex_header_row != tpl_header_row:
            raise ParserError(
                parser_messages.EXAMPLE_HEADER_ROW_MISMATCH.format(
                    file_name=file_path.name,
                    actual_row=ex_header_row,
                    expected_row=tpl_header_row,
                )
            )
        if ex_credit_row != tpl_credit_row:
            raise ParserError(
                parser_messages.EXAMPLE_CREDIT_ROW_MISMATCH.format(
                    file_name=file_path.name,
                    actual_row=ex_credit_row,
                    expected_row=tpl_credit_row,
                )
            )
        for col_idx, expected_raw in enumerate(tpl_base_headers, start=1):
            actual_raw = clean_cell_text(ex_sheet.cell(ex_header_row, col_idx).value)
            if normalize_match_key(actual_raw) != normalize_match_key(expected_raw):
                raise ParserError(
                    parser_messages.EXAMPLE_BASE_COLUMN_MISMATCH.format(
                        file_name=file_path.name,
                        col_letter=get_column_letter(col_idx),
                        row=ex_header_row,
                        actual_label=actual_raw or "(trống)",
                        expected_label=expected_raw,
                    )
                )
        ex_pairs = _find_merged_course_pairs(ex_sheet, ex_header_row)
        if not ex_pairs:
            raise ParserError(parser_messages.MISSING_COURSE_MERGES.format(file_name=file_path.name))
        if ex_pairs[0][0] < tpl_course_start_col:
            raise ParserError(
                parser_messages.EXAMPLE_COURSE_COL_MISMATCH.format(
                    file_name=file_path.name,
                    actual_col=get_column_letter(ex_pairs[0][0]),
                    expected_col=get_column_letter(tpl_course_start_col),
                )
            )
    finally:
        ex_wb.close()

    return extract_example_credits(file_path, credit_label_regex=credit_label_regex)


@dataclass(frozen=True)
class CreditAutoFill:
    """Exact Tier-1 match ready to auto-fill missing credits or output_alias."""

    course_code: str
    example_name: str
    example_credits: float | None


@dataclass(frozen=True)
class RelativeMatchCandidate:
    """Tier-2 relative or ambiguous match requiring explicit user confirmation."""

    example_entry: ExampleCourseCredit
    candidate_codes: list[str]
    reason: str  # 'relative' | 'ambiguous'


@dataclass(frozen=True)
class ExampleMatchPlan:
    """Structured matching result separating Tier-1 auto-fills, conflicts, and Tier-2 prompts."""

    auto_fills: list[CreditAutoFill]
    conflicts: list[CreditConflict]
    relative_matches: list[RelativeMatchCandidate]
    unmatched_examples: list[ExampleCourseCredit]


_LEVEL_TOKENS = frozenset({"1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "i", "ii", "iii", "iv", "v", "vi"})


def _tokenize_words(norm_text: str) -> list[str]:
    """Split normalized ASCII text into alphanumeric word tokens."""
    return re.findall(r"[a-z0-9]+", norm_text)


def _extract_level_tokens(tokens: list[str]) -> set[str]:
    """Extract course numbering / Roman numeral tokens (1, 2, i, ii, ...) to prevent cross-level mismatches."""
    return {tok for tok in tokens if tok in _LEVEL_TOKENS}


def _is_contiguous_subseq(shorter: list[str], longer: list[str]) -> bool:
    """Return True if shorter appears as a contiguous token slice inside longer."""
    n = len(shorter)
    if n == 0 or n > len(longer):
        return False
    return any(longer[i : i + n] == shorter for i in range(len(longer) - n + 1))


def _candidate_names_for_entry(entry: CourseEntry) -> list[str]:
    """Return all known names for Tier-1 exact matching: input official_name, output_alias, display_name, aliases."""
    names = [entry.official_name, entry.display_name, *entry.aliases]
    if entry.output_alias:
        names.append(entry.output_alias)
    return [name for name in names if name and name.strip()]


def match_course_code(
    raw_name: str,
    catalog: dict[str, CourseEntry],
    *,
    scope_codes: set[str] | None = None,
) -> list[str]:
    """Tier-1 exact match in courses.toml using normalized input name, output_alias, or aliases.

    Input:
        raw_name: Course header text extracted from output_example.
        catalog: Dictionary of course_code -> CourseEntry.
        scope_codes: Optional set of course_codes belonging to the active class (prioritized first).
    Output:
        List of matching course codes (empty if unmatched, >1 if ambiguous).
    """
    target_key = normalize_match_key(raw_name)
    if not target_key:
        return []
    matches: list[str] = []
    for course_code, entry in catalog.items():
        if any(normalize_match_key(name) == target_key for name in _candidate_names_for_entry(entry)):
            matches.append(course_code)
    if scope_codes and len(matches) > 1:
        scoped = [c for c in matches if c in scope_codes]
        if scoped:
            return scoped
    return matches


def match_course_code_relative(
    raw_name: str,
    catalog: dict[str, CourseEntry],
    *,
    scope_codes: set[str] | None = None,
) -> list[str]:
    """Tier-2 word-boundary prefix/containment fallback matching with number/Roman mismatch guard.

    Example: 'Triết học' matches 'TRIẾT HỌC MÁC - LÊ NIN', while 'Ngoại ngữ 1' NEVER matches 'NGOẠI NGỮ 2'.
    """
    target_key = normalize_match_key(raw_name)
    ex_tokens = _tokenize_words(target_key)
    if not ex_tokens or (len(ex_tokens) == 1 and len(ex_tokens[0]) < 4):
        return []
    ex_levels = _extract_level_tokens(ex_tokens)

    target_codes = [c for c in catalog if scope_codes is None or c in scope_codes]
    matches: list[str] = []
    for code in target_codes:
        entry = catalog[code]
        matched_this = False
        for name in _candidate_names_for_entry(entry):
            cand_norm = normalize_match_key(name)
            cand_tokens = _tokenize_words(cand_norm)
            if not cand_tokens:
                continue
            cand_levels = _extract_level_tokens(cand_tokens)
            # Block conflicting numbers/Roman numerals (e.g. 'ngoai ngu 1' vs 'ngoai ngu 2').
            if ex_levels and cand_levels and ex_levels != cand_levels:
                continue
            if ex_tokens == cand_tokens:
                matched_this = True
                break
            shorter, longer = (
                (ex_tokens, cand_tokens) if len(ex_tokens) <= len(cand_tokens) else (cand_tokens, ex_tokens)
            )
            if len(shorter) >= 2 and _is_contiguous_subseq(shorter, longer):
                matched_this = True
                break
            if len(shorter) == 1 and len(shorter[0]) >= 5 and longer[0] == shorter[0]:
                matched_this = True
                break
        if matched_this:
            matches.append(code)
    return matches


def plan_example_credit_updates(
    example_entries: list[ExampleCourseCredit],
    catalog: dict[str, CourseEntry],
    *,
    class_course_codes: set[str] | None = None,
) -> ExampleMatchPlan:
    """Classify output_example rows into Tier-1 auto-fills, credit conflicts, and Tier-2 prompts."""
    auto_fills: list[CreditAutoFill] = []
    conflicts: list[CreditConflict] = []
    relative_matches: list[RelativeMatchCandidate] = []
    unmatched_examples: list[ExampleCourseCredit] = []

    matched_catalog_codes: set[str] = set()
    pending_tier2: list[ExampleCourseCredit] = []

    # Pass 1: Tier-1 exact matches (input official_name / output_alias / aliases).
    for item in example_entries:
        exact = match_course_code(item.raw_name, catalog, scope_codes=class_course_codes)
        if len(exact) == 1:
            code = exact[0]
            matched_catalog_codes.add(code)
            entry = catalog[code]
            if item.credits is not None:
                if entry.credits is None:
                    auto_fills.append(
                        CreditAutoFill(
                            course_code=code,
                            example_name=item.raw_name,
                            example_credits=item.credits,
                        )
                    )
                elif entry.credits != item.credits:
                    conflicts.append(
                        CreditConflict(
                            course_code=code,
                            example_name=item.raw_name,
                            example_credits=item.credits,
                            catalog_credits=entry.credits,
                        )
                    )
                elif (
                    entry.output_alias is None
                    and item.raw_name.strip() != entry.official_name.strip()
                ):
                    auto_fills.append(
                        CreditAutoFill(
                            course_code=code,
                            example_name=item.raw_name,
                            example_credits=None,
                        )
                    )
        elif len(exact) > 1:
            relative_matches.append(
                RelativeMatchCandidate(
                    example_entry=item,
                    candidate_codes=exact,
                    reason="ambiguous",
                )
            )
        else:
            pending_tier2.append(item)

    # Pass 2: Tier-2 relative matches only against remaining unmatched courses (prioritizing active class).
    remaining_scope = (
        {c for c in class_course_codes if c in catalog and c not in matched_catalog_codes}
        if class_course_codes is not None
        else {c for c in catalog if c not in matched_catalog_codes}
    )
    for item in pending_tier2:
        rel = match_course_code_relative(item.raw_name, catalog, scope_codes=remaining_scope)
        if not rel and class_course_codes is not None:
            # Also check unmatched catalog courses outside the class only if needed? No —
            # stay focused on the active class to avoid prompting unrelated classes' courses.
            pass
        if rel:
            relative_matches.append(
                RelativeMatchCandidate(
                    example_entry=item,
                    candidate_codes=rel,
                    reason="relative",
                )
            )
        elif item.credits is not None:
            unmatched_examples.append(item)

    return ExampleMatchPlan(
        auto_fills=auto_fills,
        conflicts=conflicts,
        relative_matches=relative_matches,
        unmatched_examples=unmatched_examples,
    )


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
