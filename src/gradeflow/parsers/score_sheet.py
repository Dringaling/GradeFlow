"""Dynamic parser for per-course Excel score sheets (BangDiemLopHP_*.xlsx)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
import re

from openpyxl import load_workbook

from gradeflow.errors import ParserError
from gradeflow.messages import parser as parser_messages
from gradeflow.parsers import (
    clean_cell_text,
    compute_file_sha256,
    normalize_match_key,
    parse_date_to_iso,
)

DEFAULT_SPECIAL_CODES = ("K", "VT", "CT")
DEFAULT_PASS_VALUES = ("Đ", "DAT", "ĐẠT", "P")
DEFAULT_FAIL_VALUES = ("KĐ", "KDAT", "KHÔNG ĐẠT", "F")


@dataclass(frozen=True)
class ParserWarning:
    """Non-fatal audit warning emitted while parsing a score sheet."""

    student_id: str | None
    course_code: str | None
    severity: str
    issue_code: str
    message_vi: str


@dataclass(frozen=True)
class ParsedExamRow:
    """Normalized student exam row extracted from one score sheet."""

    student_id: str
    full_name: str
    score_ck: Decimal | None
    score_th: Decimal | None
    score_hp: Decimal | None
    score_raw_text: str | None
    letter_grade: str | None
    status: str
    note: str | None
    cohort: str | None = None
    class_label: str | None = None
    group_no: str | None = None


@dataclass(frozen=True)
class ParsedScoreSheet:
    """Complete structured output from parsing a single score sheet workbook."""

    file_path: Path
    file_name: str
    file_sha256: str
    official_name: str
    object_code: str
    course_code: str
    academic_year: str
    class_code: str
    extra_tags: str | None
    attempt_no: int
    exam_date: str | None
    score_type: str
    system_calc_at: str | None
    exported_at: str | None
    records: list[ParsedExamRow] = field(default_factory=list)
    warnings: list[ParserWarning] = field(default_factory=list)


def parse_object_code(object_code: str) -> tuple[str, str, str, str | None]:
    """Split ĐỐI TƯỢNG into (course_code, academic_year, class_code, extra_tags).

    Input:
        object_code: Raw dot-separated string such as 'GENB03.2627.XNTHK3.TH.T81T82'.
    Output:
        Tuple of 4 items; everything after the 3rd segment is kept verbatim in extra_tags.
    """
    cleaned = clean_cell_text(object_code)
    parts = [segment.strip() for segment in cleaned.split(".") if segment.strip()]
    course_code = parts[0] if len(parts) >= 1 else ""
    academic_year = parts[1] if len(parts) >= 2 else ""
    class_code = parts[2] if len(parts) >= 3 else ""
    extra_tags = ".".join(parts[3:]) if len(parts) > 3 else None
    return course_code, academic_year, class_code, extra_tags


def _parse_decimal_cell(raw_value: object) -> tuple[Decimal | None, str]:
    """Parse a numeric or comma-decimal text cell into Decimal while preserving raw text."""
    raw_text = clean_cell_text(raw_value)
    if not raw_text:
        return None, ""
    if isinstance(raw_value, bool):
        return None, raw_text
    if isinstance(raw_value, (int, float, Decimal)):
        try:
            return Decimal(str(raw_value)), raw_text
        except InvalidOperation:
            return None, raw_text
    normalized = raw_text.replace(",", ".")
    try:
        return Decimal(normalized), raw_text
    except InvalidOperation:
        return None, raw_text


def _extract_weight(header_text: str) -> Decimal | None:
    """Extract a percentage weight (e.g., '75%' -> Decimal('0.75')) from a column header."""
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*%", header_text)
    if not match:
        return None
    percent = Decimal(match.group(1).replace(",", "."))
    return percent / Decimal("100")


def _extract_after_label(row_text: str, label_pattern: str) -> str | None:
    """Return the trimmed substring following a regex label match in a row."""
    match = re.search(label_pattern, row_text, flags=re.IGNORECASE)
    if not match:
        return None
    extracted = row_text[match.end() :].strip(" :\t")
    return extracted or None


def _classify_special_code(raw_upper: str) -> str | None:
    """Map special exam status codes (K, VT, CT) to schema status enum values."""
    if raw_upper == "K":
        return "special_k"
    if raw_upper in ("VT", "CT"):
        return "absent"
    return None


def _detect_weighted_component_columns(header_cells: list[str]) -> list[tuple[int, str, Decimal]]:
    """Return (col_idx, header_text, weight_fraction) for every column header containing a '%' weight."""
    components: list[tuple[int, str, Decimal]] = []
    for idx, raw_header in enumerate(header_cells):
        weight = _extract_weight(raw_header)
        if weight is None:
            continue
        norm = normalize_match_key(raw_header)
        if "diem hp" in norm or "diem hoc phan" in norm or "xep loai" in norm or "bac" in norm:
            continue
        components.append((idx, raw_header, weight))
    return components


def _detect_columns(header_cells: list[str]) -> dict[str, int | Decimal | None]:
    """Dynamically locate student, score, component, grade, and note column indices."""
    col_map: dict[str, int | Decimal | None] = {
        "student_id": None,
        "full_name": None,
        "cohort": None,
        "class_label": None,
        "group_no": None,
        "score_hp": None,
        "score_ck": None,
        "score_th": None,
        "weight_ck": None,
        "weight_th": None,
        "letter_grade": None,
        "rank_pass_fail": None,
        "note": None,
    }
    for idx, raw_header in enumerate(header_cells):
        norm = normalize_match_key(raw_header)
        if not norm:
            continue
        if col_map["student_id"] is None and norm in ("ma sv", "masv", "ma sinh vien"):
            col_map["student_id"] = idx
        elif col_map["full_name"] is None and ("ho va ten" in norm or norm == "ho ten"):
            col_map["full_name"] = idx
        elif col_map["cohort"] is None and norm in ("khoa", "cohort"):
            col_map["cohort"] = idx
        elif col_map["class_label"] is None and norm == "lop":
            col_map["class_label"] = idx
        elif col_map["group_no"] is None and norm in ("to", "nhom", "group"):
            col_map["group_no"] = idx
        elif "diem hp (bac)" in norm or ("bac" in norm and "diem" in norm):
            col_map["letter_grade"] = idx
        elif col_map["score_hp"] is None and ("diem hp" in norm or "diem hoc phan" in norm):
            col_map["score_hp"] = idx
        elif col_map["score_ck"] is None and ("cuoi ky" in norm or norm == "ck"):
            col_map["score_ck"] = idx
            col_map["weight_ck"] = _extract_weight(raw_header)
        elif col_map["score_th"] is None and ("thuc hanh" in norm or "lam sang" in norm or norm == "th"):
            col_map["score_th"] = idx
            col_map["weight_th"] = _extract_weight(raw_header)
        elif col_map["rank_pass_fail"] is None and "xep loai" in norm:
            col_map["rank_pass_fail"] = idx
        elif col_map["note"] is None and "ghi chu" in norm:
            col_map["note"] = idx
    return col_map


def parse_score_sheet(
    file_path: Path,
    *,
    pass_threshold: Decimal = Decimal("4.0"),
    verify_component_formula: bool = True,
    score_decimals: int = 1,
    special_codes: tuple[str, ...] = DEFAULT_SPECIAL_CODES,
    pass_values: tuple[str, ...] = DEFAULT_PASS_VALUES,
    fail_values: tuple[str, ...] = DEFAULT_FAIL_VALUES,
) -> ParsedScoreSheet:
    """Parse a per-course score sheet workbook without hardcoding row/column indexes.

    Input:
        file_path: Path to an .xlsx score sheet workbook.
        pass_threshold: Minimum numeric score considered 'passed'.
        verify_component_formula: When True and CK/TH weights exist, warn on HP mismatch.
        score_decimals: Rounding precision for component cross-checks.
        special_codes: Codes like K, VT, CT handled without raising parse errors.
        pass_values / fail_values: Recognized strings for pass/fail XẾP LOẠI.
    Output:
        ParsedScoreSheet containing metadata, normalized rows, and optional warnings.
    """
    if not file_path.exists():
        raise ParserError(parser_messages.FILE_NOT_FOUND.format(path=file_path))

    try:
        workbook = load_workbook(file_path, data_only=True, read_only=True)
    except Exception as exc:
        raise ParserError(
            parser_messages.UNREADABLE_WORKBOOK.format(path=file_path, detail=str(exc))
        ) from exc

    try:
        sheet = workbook.active
        all_rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()

    header_row_idx: int | None = None
    col_map: dict[str, int | Decimal | None] = {}
    component_cols: list[tuple[int, str, Decimal]] = []
    for row_idx, row_values in enumerate(all_rows):
        cells_text = [clean_cell_text(cell) for cell in row_values]
        normalized_cells = [normalize_match_key(text) for text in cells_text]
        if any(cell in ("ma sv", "masv", "ma sinh vien") for cell in normalized_cells):
            header_row_idx = row_idx
            col_map = _detect_columns(cells_text)
            component_cols = _detect_weighted_component_columns(cells_text)
            break

    if header_row_idx is None or col_map.get("student_id") is None:
        raise ParserError(parser_messages.MISSING_STUDENT_HEADER.format(file_name=file_path.name))

    official_name = ""
    object_code = ""
    attempt_no = 1
    exam_date: str | None = None
    for row_values in all_rows[:header_row_idx]:
        joined = clean_cell_text(" ".join(clean_cell_text(v) for v in row_values if v is not None))
        if not joined:
            continue
        if not official_name:
            found = _extract_after_label(joined, r"KẾT\s*QUẢ\s*THI\s*HỌC\s*PHẦN\s*:")
            if found:
                official_name = found
        if not object_code:
            found = _extract_after_label(joined, r"ĐỐI\s*TƯỢNG\s*:")
            if found:
                object_code = found
        attempt_found = _extract_after_label(joined, r"LẦN\s*THI\s*:")
        if attempt_found:
            match = re.search(r"\d+", attempt_found)
            if match:
                attempt_no = int(match.group(0))
        date_found = _extract_after_label(joined, r"NGÀY\s*THI\s*:")
        if date_found:
            exam_date = parse_date_to_iso(date_found)

    if not object_code:
        raise ParserError(parser_messages.MISSING_OBJECT_CODE.format(file_name=file_path.name))

    course_code, academic_year, class_code, extra_tags = parse_object_code(object_code)
    has_score_hp_col = col_map["score_hp"] is not None
    has_rank_col = col_map["rank_pass_fail"] is not None
    score_type = "numeric" if has_score_hp_col else ("pass_fail" if has_rank_col else "numeric")
    use_weighted_components = not has_score_hp_col and not has_rank_col
    component_weights_valid = False

    special_upper = {code.upper() for code in special_codes}
    pass_upper = {val.upper() for val in pass_values}
    fail_upper = {val.upper() for val in fail_values}
    quantize_unit = Decimal("1").scaleb(-score_decimals)

    records: list[ParsedExamRow] = []
    warnings: list[ParserWarning] = []
    if use_weighted_components:
        if not component_cols:
            warnings.append(
                ParserWarning(
                    student_id=None,
                    course_code=course_code,
                    severity="error",
                    issue_code="missing_component_weights",
                    message_vi=parser_messages.MISSING_COMPONENT_WEIGHTS.format(
                        file_name=file_path.name
                    ),
                )
            )
        else:
            total_weight = sum((weight for _, _, weight in component_cols), Decimal("0"))
            if total_weight == Decimal("1"):
                component_weights_valid = True
            else:
                total_pct = (total_weight * Decimal("100")).normalize()
                warnings.append(
                    ParserWarning(
                        student_id=None,
                        course_code=course_code,
                        severity="error",
                        issue_code="invalid_component_weights",
                        message_vi=parser_messages.INVALID_COMPONENT_WEIGHTS.format(
                            file_name=file_path.name,
                            total_pct=f"{total_pct:f}",
                        ),
                    )
                )
    system_calc_at: str | None = None
    exported_at: str | None = None
    consecutive_empty_rows = 0

    for row_values in all_rows[header_row_idx + 1 :]:
        joined = clean_cell_text(" ".join(clean_cell_text(v) for v in row_values if v is not None))
        if not joined:
            consecutive_empty_rows += 1
            if consecutive_empty_rows >= 2:
                continue
            continue
        consecutive_empty_rows = 0

        if joined.lower().startswith(("kí hiệu:", "ký hiệu:", "thông tin ngày giờ")):
            calc_found = _extract_after_label(joined, r"Thông\s*tin\s*ngày\s*giờ\s*bảng\s*điểm\s*:")
            if calc_found:
                system_calc_at = calc_found
            export_found = _extract_after_label(joined, r"Thông\s*tin\s*ngày\s*giờ\s*xuất\s*:")
            if export_found:
                exported_at = export_found
            continue

        student_id_idx = int(col_map["student_id"])
        student_id = clean_cell_text(row_values[student_id_idx]) if student_id_idx < len(row_values) else ""
        if not student_id:
            continue

        full_name_idx = col_map["full_name"]
        full_name = (
            clean_cell_text(row_values[int(full_name_idx)])
            if full_name_idx is not None and int(full_name_idx) < len(row_values)
            else ""
        )
        note_idx = col_map["note"]
        note_text = (
            clean_cell_text(row_values[int(note_idx)])
            if note_idx is not None and int(note_idx) < len(row_values)
            else ""
        ) or None
        letter_idx = col_map["letter_grade"]
        letter_grade = (
            clean_cell_text(row_values[int(letter_idx)])
            if letter_idx is not None and int(letter_idx) < len(row_values)
            else ""
        ) or None

        score_ck: Decimal | None = None
        score_th: Decimal | None = None
        if col_map["score_ck"] is not None and int(col_map["score_ck"]) < len(row_values):
            score_ck, _ = _parse_decimal_cell(row_values[int(col_map["score_ck"])])
        if col_map["score_th"] is not None and int(col_map["score_th"]) < len(row_values):
            score_th, _ = _parse_decimal_cell(row_values[int(col_map["score_th"])])

        score_hp: Decimal | None = None
        score_raw_text: str | None = None
        status = "other"

        if score_type == "pass_fail" and has_rank_col:
            rank_idx = int(col_map["rank_pass_fail"])
            raw_rank = clean_cell_text(row_values[rank_idx]) if rank_idx < len(row_values) else ""
            score_raw_text = raw_rank or None
            rank_upper = raw_rank.upper()
            if rank_upper in pass_upper:
                status = "pass_dk"
            elif rank_upper in fail_upper:
                status = "fail_dk"
            elif rank_upper in special_upper:
                status = _classify_special_code(rank_upper) or "other"
        elif has_score_hp_col:
            hp_idx = int(col_map["score_hp"])
            raw_hp_cell = row_values[hp_idx] if hp_idx < len(row_values) else None
            parsed_hp, raw_text = _parse_decimal_cell(raw_hp_cell)
            score_raw_text = raw_text or None
            raw_upper = raw_text.upper()
            if parsed_hp is not None:
                score_hp = parsed_hp
                status = "passed" if parsed_hp >= pass_threshold else "failed"
            elif raw_upper in special_upper:
                status = _classify_special_code(raw_upper) or "other"
            elif raw_upper in pass_upper:
                status = "pass_dk"
            elif raw_upper in fail_upper:
                status = "fail_dk"
        elif use_weighted_components and component_weights_valid:
            weighted_sum = Decimal("0")
            special_found: tuple[str, str] | None = None
            missing_col: str | None = None
            for comp_idx, comp_header, comp_weight in component_cols:
                raw_cell = row_values[comp_idx] if comp_idx < len(row_values) else None
                parsed_val, raw_text = _parse_decimal_cell(raw_cell)
                raw_upper = raw_text.upper()
                if parsed_val is not None:
                    weighted_sum += parsed_val * comp_weight
                elif raw_upper in special_upper:
                    special_found = (raw_upper, raw_text)
                    break
                else:
                    missing_col = comp_header
                    break
            if special_found is not None:
                code_upper, code_raw = special_found
                status = _classify_special_code(code_upper) or "other"
                score_raw_text = code_raw
            elif missing_col is not None:
                warnings.append(
                    ParserWarning(
                        student_id=student_id,
                        course_code=course_code,
                        severity="warning",
                        issue_code="missing_component_score",
                        message_vi=parser_messages.MISSING_COMPONENT_SCORE.format(
                            course_code=course_code,
                            student_id=student_id,
                            column=missing_col,
                        ),
                    )
                )
            else:
                score_hp = weighted_sum.quantize(quantize_unit, rounding=ROUND_HALF_UP)
                score_raw_text = str(score_hp)
                status = "passed" if score_hp >= pass_threshold else "failed"

        if (
            not use_weighted_components
            and verify_component_formula
            and score_hp is not None
            and score_ck is not None
            and score_th is not None
            and isinstance(col_map["weight_ck"], Decimal)
            and isinstance(col_map["weight_th"], Decimal)
        ):
            expected = (
                score_ck * col_map["weight_ck"] + score_th * col_map["weight_th"]
            ).quantize(quantize_unit, rounding=ROUND_HALF_UP)
            if expected != score_hp.quantize(quantize_unit, rounding=ROUND_HALF_UP):
                warnings.append(
                    ParserWarning(
                        student_id=student_id,
                        course_code=course_code,
                        severity="warning",
                        issue_code="formula_mismatch",
                        message_vi=parser_messages.FORMULA_MISMATCH.format(
                            course_code=course_code,
                            student_id=student_id,
                            hp_score=str(score_hp),
                            expected_score=str(expected),
                        ),
                    )
                )

        cohort_idx = col_map["cohort"]
        cohort = (
            clean_cell_text(row_values[int(cohort_idx)])
            if cohort_idx is not None and int(cohort_idx) < len(row_values)
            else ""
        ) or None
        class_idx = col_map["class_label"]
        class_label = (
            clean_cell_text(row_values[int(class_idx)])
            if class_idx is not None and int(class_idx) < len(row_values)
            else ""
        ) or None
        group_idx = col_map["group_no"]
        group_no = (
            clean_cell_text(row_values[int(group_idx)])
            if group_idx is not None and int(group_idx) < len(row_values)
            else ""
        ) or None

        records.append(
            ParsedExamRow(
                student_id=student_id,
                full_name=full_name,
                score_ck=score_ck,
                score_th=score_th,
                score_hp=score_hp,
                score_raw_text=score_raw_text,
                letter_grade=letter_grade,
                status=status,
                note=note_text,
                cohort=cohort,
                class_label=class_label,
                group_no=group_no,
            )
        )

    return ParsedScoreSheet(
        file_path=file_path,
        file_name=file_path.name,
        file_sha256=compute_file_sha256(file_path),
        official_name=official_name or course_code,
        object_code=object_code,
        course_code=course_code,
        academic_year=academic_year,
        class_code=class_code,
        extra_tags=extra_tags,
        attempt_no=attempt_no,
        exam_date=exam_date,
        score_type=score_type,
        system_calc_at=system_calc_at,
        exported_at=exported_at,
        records=records,
        warnings=warnings,
    )
