"""Excel summary workbook exporter supporting both values and formula modes."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
import re
import shutil
import subprocess

from openpyxl import load_workbook
from openpyxl.cell.cell import Cell
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from gradeflow.calculator import ClassReport
from gradeflow.config import OutputConfig
from gradeflow.errors import ExportError
from gradeflow.messages import common as common_messages
from gradeflow.messages import exporter as exporter_messages
from gradeflow.parsers import is_temp_office_file

STRAY_OUTPUT_PATTERN = re.compile(r"^([A-Za-z0-9_-]+)_(\d{8})_(\d+)\.xlsx$", re.IGNORECASE)


@dataclass(frozen=True)
class _CellStyleSnapshot:
    """Detached copy of an openpyxl cell's visual styling."""

    font: object
    fill: object
    border: object
    alignment: object
    number_format: str


def _snapshot_style(source_cell: Cell) -> _CellStyleSnapshot:
    """Capture a cell's style before any worksheet cell mutations occur."""
    return _CellStyleSnapshot(
        font=copy(source_cell.font),
        fill=copy(source_cell.fill),
        border=copy(source_cell.border),
        alignment=copy(source_cell.alignment),
        number_format=source_cell.number_format,
    )


def _apply_style(snapshot: _CellStyleSnapshot, target_cell: Cell) -> None:
    """Apply a detached style snapshot onto target_cell."""
    target_cell.font = copy(snapshot.font)
    target_cell.fill = copy(snapshot.fill)
    target_cell.border = copy(snapshot.border)
    target_cell.alignment = copy(snapshot.alignment)
    target_cell.number_format = snapshot.number_format


def _decimal_to_excel_number(value: Decimal) -> int | float:
    """Convert Decimal to int if exact whole number, else float for Excel cells."""
    return int(value) if value == value.to_integral_value() else float(value)


def resolve_output_filename(
    output_dir: Path,
    output_cfg: OutputConfig,
    class_key: str,
    *,
    explicit_filename: str = "",
    date_str: str | None = None,
) -> Path:
    """Resolve the destination .xlsx path using explicit override or auto-increment pattern.

    Input:
        output_dir: Directory where exported workbooks are written.
        output_cfg: OutputConfig carrying filename_pattern.
        class_key: Class directory key.
        explicit_filename: Non-empty class override filename, if configured.
        date_str: Optional YYYYMMDD override (defaults to today).
    Output:
        Path to a non-colliding .xlsx file inside output_dir.
    """
    if explicit_filename.strip():
        return output_dir / explicit_filename.strip()

    today = date_str or datetime.now().strftime("%Y%m%d")
    pattern = output_cfg.filename_pattern
    if "{count" not in pattern:
        return output_dir / pattern.format(class_key=class_key, date=today, count=1)

    count = 1
    while True:
        candidate = output_dir / pattern.format(class_key=class_key, date=today, count=count)
        if not candidate.exists():
            return candidate
        count += 1


def _try_libreoffice_recalc(file_path: Path) -> str | None:
    """Attempt headless LibreOffice recalculation to populate formula cached values."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return exporter_messages.LIBREOFFICE_NOT_FOUND

    try:
        result = subprocess.run(
            [
                soffice,
                "--headless",
                "--convert-to",
                "xlsx",
                "--outdir",
                str(file_path.parent),
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            return exporter_messages.LIBREOFFICE_RECALC_FAILED.format(detail=result.stderr.strip())
    except Exception as exc:
        return exporter_messages.LIBREOFFICE_RECALC_FAILED.format(detail=str(exc))
    return None


def migrate_stray_output_files(
    output_dir: Path,
    *,
    active_class_key: str | None = None,
    explicit_filename: str = "",
) -> list[tuple[Path, Path]]:
    """Move misplaced .xlsx export files sitting at root output_dir into output_dir/<class_key>/.

    Moves all files matching `<CLASS>_YYYYMMDD_NN.xlsx` (for any class) plus any file matching
    active_class_key prefix or explicit_filename. Never overwrites existing destination files:
    auto-increments the counter or appends `_oldN` if a filename collision occurs.
    """
    if not output_dir.is_dir():
        return []

    moved: list[tuple[Path, Path]] = []
    explicit_clean = explicit_filename.strip()

    for entry in sorted(output_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_file() or entry.suffix.lower() != ".xlsx" or is_temp_office_file(entry):
            continue

        match = STRAY_OUTPUT_PATTERN.match(entry.name)
        target_class: str | None = None
        if match:
            target_class = match.group(1)
        elif active_class_key and (
            (explicit_clean and entry.name == explicit_clean)
            or entry.name.startswith(f"{active_class_key}_")
        ):
            target_class = active_class_key

        if not target_class:
            continue

        dest_dir = output_dir / target_class
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / entry.name

        if dest_path.exists():
            if match:
                cls_part, date_part, count_str = match.group(1), match.group(2), match.group(3)
                width = max(2, len(count_str))
                count = int(count_str) + 1
                while True:
                    candidate = dest_dir / f"{cls_part}_{date_part}_{count:0{width}d}.xlsx"
                    if not candidate.exists():
                        dest_path = candidate
                        break
                    count += 1
            else:
                suffix_idx = 1
                while True:
                    candidate = dest_dir / f"{entry.stem}_old{suffix_idx}{entry.suffix}"
                    if not candidate.exists():
                        dest_path = candidate
                        break
                    suffix_idx += 1

        shutil.move(str(entry), str(dest_path))
        moved.append((entry, dest_path))

    return moved


def _apply_failing_conditional_formatting(
    sheet,
    *,
    numeric_final_cols: list[int],
    pass_fail_final_cols: list[int],
    first_row: int,
    last_row: int,
    pass_threshold: Decimal,
) -> None:
    """Apply yellow-fill + bold-red-font Excel Conditional Formatting to right-hand course score columns.

    - Numeric courses: `AND(ISNUMBER(<COL>6),<COL>6<threshold)` (highlights < threshold; skips blanks/text).
    - Pass/fail courses: `<COL>6="KĐ"` (highlights failed grades; skips 'Đ' and blanks).
    """
    if last_row < first_row or (not numeric_final_cols and not pass_fail_final_cols):
        return

    yellow_fill = PatternFill(start_color="FFFFFF00", end_color="FFFFFF00", fill_type="solid")
    red_bold_font = Font(color="FFFF0000", bold=True)
    threshold_float = float(pass_threshold)
    threshold_str = (
        str(int(threshold_float)) if threshold_float.is_integer() else f"{threshold_float:g}"
    )

    for col_idx in numeric_final_cols:
        col_letter = get_column_letter(col_idx)
        cell_range = f"{col_letter}{first_row}:{col_letter}{last_row}"
        formula = f"AND(ISNUMBER({col_letter}{first_row}),{col_letter}{first_row}<{threshold_str})"
        sheet.conditional_formatting.add(
            cell_range,
            FormulaRule(
                formula=[formula],
                stopIfTrue=False,
                fill=yellow_fill,
                font=red_bold_font,
            ),
        )

    for col_idx in pass_fail_final_cols:
        col_letter = get_column_letter(col_idx)
        cell_range = f"{col_letter}{first_row}:{col_letter}{last_row}"
        formula = f'{col_letter}{first_row}="KĐ"'
        sheet.conditional_formatting.add(
            cell_range,
            FormulaRule(
                formula=[formula],
                stopIfTrue=False,
                fill=yellow_fill,
                font=red_bold_font,
            ),
        )


def export_class_report(
    report: ClassReport,
    template_path: Path,
    output_dir: Path,
    output_cfg: OutputConfig,
    *,
    mode_override: str | None = None,
    date_str: str | None = None,
    blank_unconfigured_courses: set[str] | None = None,
) -> Path:
    """Render a ClassReport into an .xlsx workbook cloned from output_template.xlsx.

    Input:
        report: Aggregated ClassReport produced by calculate_class_report.
        template_path: Path to templates/output_template.xlsx.
        output_dir: Destination directory for output files.
        output_cfg: Export settings from rules.toml.
        mode_override: Optional 'values' or 'formula' override.
        date_str: Optional YYYYMMDD override for deterministic filenames.
        blank_unconfigured_courses: Optional set of unconfigured course keys explicitly
            approved by the user to render as blank columns without ĐVHT, GPA, or CF.
    Output:
        Path to the written .xlsx file. Raises ExportError on missing credits/template or IO error.
    """
    class_cfg = report.class_config
    value_mode = mode_override or output_cfg.value_mode
    blank_set = set(blank_unconfigured_courses or ())

    # Validate credits for every GPA-counted course before touching the workbook.
    for code in [*class_cfg.hk1, *class_cfg.hk2]:
        if report.course_types.get(code) == "pass_fail" or code in blank_set:
            continue
        credits = report.course_credits.get(code)
        if credits is None or credits <= 0:
            if code in report.unconfigured_courses:
                raise ExportError(
                    exporter_messages.UNCONFIGURED_COURSE_MISSING_CREDITS.format(
                        course_code=code,
                        class_key=class_cfg.class_key,
                    )
                )
            raise ExportError(
                exporter_messages.MISSING_CREDITS.format(
                    course_code=code,
                    credits=credits,
                    class_key=class_cfg.class_key,
                )
            )

    if not template_path.exists():
        raise ExportError(exporter_messages.TEMPLATE_NOT_FOUND.format(path=template_path))

    output_dir.mkdir(parents=True, exist_ok=True)
    moved_files = migrate_stray_output_files(
        output_dir,
        active_class_key=class_cfg.class_key,
        explicit_filename=class_cfg.output_filename,
    )
    for src_path, dst_path in moved_files:
        print(f"  [Gom file xuất cũ] Đã chuyển '{src_path.name}' -> '{dst_path}'.")

    class_output_dir = output_dir / class_cfg.class_key
    class_output_dir.mkdir(parents=True, exist_ok=True)
    target_path = resolve_output_filename(
        class_output_dir,
        output_cfg,
        class_cfg.class_key,
        explicit_filename=class_cfg.output_filename,
        date_str=date_str,
    )

    workbook = load_workbook(template_path)
    sheet = workbook.active
    sheet.title = output_cfg.sheet_name_pattern.format(class_key=class_cfg.class_key)[:31]
    # Always clear stale template conditional formatting before building dynamic rules.
    sheet.conditional_formatting._cf_rules.clear()

    # Detect 17-col 4-group template ({{hk1_no_gpa_course}} + {{hk2no_gpa_course}} + summaries at O/P/Q)
    # vs legacy 15-col 3-group template (summaries at M/N/O).
    c11_val = str(sheet.cell(4, 11).value or "").strip()
    c13_val = str(sheet.cell(4, 13).value or "").strip()
    is_four_group_template = (
        c11_val == "{{hk1_no_gpa_course}}"
        or c13_val in ("{{hk2no_gpa_course}}", "{{hk2_no_gpa_course}}")
    )
    sum_tpl_cols = (15, 16, 17) if is_four_group_template else (13, 14, 15)
    max_tpl_col = sum_tpl_cols[2]

    # Snapshot detached styles and column widths BEFORE mutating any cell.
    style_hk1_l = _snapshot_style(sheet.cell(4, 7))
    style_hk1_r = _snapshot_style(sheet.cell(4, 8))
    style_hk2_l = _snapshot_style(sheet.cell(4, 9))
    style_hk2_r = _snapshot_style(sheet.cell(4, 10))
    style_hk1_ng_l = _snapshot_style(sheet.cell(4, 11))
    style_hk1_ng_r = _snapshot_style(sheet.cell(4, 12))
    if is_four_group_template:
        style_hk2_ng_l = _snapshot_style(sheet.cell(4, 13))
        style_hk2_ng_r = _snapshot_style(sheet.cell(4, 14))
    else:
        style_hk2_ng_l = style_hk1_ng_l
        style_hk2_ng_r = style_hk1_ng_r
    style_sum_hk1 = _snapshot_style(sheet.cell(4, sum_tpl_cols[0]))
    style_sum_hk2 = _snapshot_style(sheet.cell(4, sum_tpl_cols[1]))
    style_sum_year = _snapshot_style(sheet.cell(4, sum_tpl_cols[2]))
    style_r5_hk1_r = _snapshot_style(sheet.cell(5, 8))
    style_r5_sum = _snapshot_style(sheet.cell(5, sum_tpl_cols[0]))
    style_r6_base = [_snapshot_style(sheet.cell(6, c)) for c in range(1, 7)]
    style_r6_l = _snapshot_style(sheet.cell(6, 7))
    style_r6_r = _snapshot_style(sheet.cell(6, 8))
    style_r6_sum = _snapshot_style(sheet.cell(6, sum_tpl_cols[0]))

    # Expand grouped XML <col min="7" max="..." width="..."/> definitions so every
    # column in the range captures the real template width (not openpyxl default 13.0).
    col_widths: dict[int, float] = {}
    for dim in list(sheet.column_dimensions.values()):
        if dim.width is None:
            continue
        start_col = dim.min or 1
        end_col = dim.max or start_col
        for col_idx in range(start_col, end_col + 1):
            if 7 <= col_idx <= max_tpl_col:
                col_widths[col_idx] = float(dim.width)

    # Clear stale grouped column dimensions from G onward before assigning exact widths.
    for key in list(sheet.column_dimensions.keys()):
        dim = sheet.column_dimensions[key]
        if (dim.min or 0) >= 7:
            del sheet.column_dimensions[key]

    def _set_col_width(target_col: int, template_col: int) -> None:
        width = col_widths.get(template_col)
        if width is not None:
            target_letter = get_column_letter(target_col)
            target_dim = sheet.column_dimensions[target_letter]
            target_dim.min = target_col
            target_dim.max = target_col
            target_dim.width = width

    # Remove old dynamic merges so we can re-merge exact course pairs and title banners.
    for rng in list(sheet.merged_cells.ranges):
        if rng.max_col >= 7:
            sheet.unmerge_cells(str(rng))

    # Clear template placeholder area from column 7 onward.
    for row_idx in (1, 2, 4, 5, 6):
        for col_idx in range(7, max(sheet.max_column, max_tpl_col) + 1):
            sheet.cell(row_idx, col_idx).value = None

    # Runtime split based purely on courses.toml score_type (no_gpa is never stored in ClassConfig):
    # hk1 -> (hk1_gpa, hk1_no_gpa); hk2 -> (hk2_gpa, hk2_no_gpa).
    hk1_gpa_codes = [c for c in class_cfg.hk1 if report.course_types.get(c) != "pass_fail"]
    hk1_ng_codes = [c for c in class_cfg.hk1 if report.course_types.get(c) == "pass_fail"]
    hk2_gpa_codes = [c for c in class_cfg.hk2 if report.course_types.get(c) != "pass_fail"]
    hk2_ng_codes = [c for c in class_cfg.hk2 if report.course_types.get(c) == "pass_fail"]

    if is_four_group_template:
        # Empty no_gpa groups are omitted; hk1_gpa/hk2_gpa keep 1 blank pair when empty.
        course_order: list[tuple[str | None, str]] = [
            *([(code, "hk1") for code in hk1_gpa_codes] or [(None, "hk1")]),
            *([(code, "hk2") for code in hk2_gpa_codes] or [(None, "hk2")]),
            *[(code, "hk1_no_gpa") for code in hk1_ng_codes],
            *[(code, "hk2_no_gpa") for code in hk2_ng_codes],
        ]
    else:
        # Legacy 15-col 3-group template compatibility (single combined no_gpa group).
        combined_ng_codes = [*hk1_ng_codes, *hk2_ng_codes]
        course_order = [
            *([(code, "hk1") for code in hk1_gpa_codes] or [(None, "hk1")]),
            *([(code, "hk2") for code in hk2_gpa_codes] or [(None, "hk2")]),
            *([(code, "no_gpa") for code in combined_ng_codes] or [(None, "no_gpa")]),
        ]

    col_cursor = 7
    hk1_start_col: int | None = None
    hk1_end_col: int | None = None
    hk2_start_col: int | None = None
    hk2_end_col: int | None = None
    course_columns: dict[str, tuple[int, int]] = {}

    for code, group in course_order:
        left_col, right_col = col_cursor, col_cursor + 1
        if code is not None:
            course_columns[code] = (left_col, right_col)

        if group == "hk1":
            _apply_style(style_hk1_l, sheet.cell(4, left_col))
            _apply_style(style_hk1_r, sheet.cell(4, right_col))
            _set_col_width(left_col, 7)
            _set_col_width(right_col, 8)
            if code is not None:
                if hk1_start_col is None:
                    hk1_start_col = left_col
                hk1_end_col = right_col
        elif group == "hk2":
            _apply_style(style_hk2_l, sheet.cell(4, left_col))
            _apply_style(style_hk2_r, sheet.cell(4, right_col))
            _set_col_width(left_col, 9)
            _set_col_width(right_col, 10)
            if code is not None:
                if hk2_start_col is None:
                    hk2_start_col = left_col
                hk2_end_col = right_col
        elif group == "hk1_no_gpa":
            _apply_style(style_hk1_ng_l, sheet.cell(4, left_col))
            _apply_style(style_hk1_ng_r, sheet.cell(4, right_col))
            _set_col_width(left_col, 11)
            _set_col_width(right_col, 12)
        else:
            _apply_style(style_hk2_ng_l, sheet.cell(4, left_col))
            _apply_style(style_hk2_ng_r, sheet.cell(4, right_col))
            _set_col_width(left_col, 13 if is_four_group_template else 11)
            _set_col_width(right_col, 14 if is_four_group_template else 12)

        header_value = report.course_labels.get(code, code) if code is not None else None
        sheet.cell(4, left_col, header_value)
        sheet.merge_cells(start_row=4, start_column=left_col, end_row=4, end_column=right_col)

        # Row 5 credits MUST sit in the RIGHT column so SUMPRODUCT ignores left-column text.
        is_no_gpa_group = group in ("no_gpa", "hk1_no_gpa", "hk2_no_gpa")
        if (
            code is not None
            and code not in blank_set
            and not is_no_gpa_group
            and report.course_types.get(code) != "pass_fail"
        ):
            credit_val = report.course_credits[code]
            right_credit_cell = sheet.cell(5, right_col, _decimal_to_excel_number(credit_val))
            _apply_style(style_r5_hk1_r, right_credit_cell)
        else:
            _apply_style(style_r5_hk1_r, sheet.cell(5, right_col))

        col_cursor += 2

    sum_hk1_col = col_cursor
    sum_hk2_col = col_cursor + 1
    sum_year_col = col_cursor + 2

    for col_idx, template_col, header_text, proto in (
        (sum_hk1_col, sum_tpl_cols[0], class_cfg.hk1_header, style_sum_hk1),
        (sum_hk2_col, sum_tpl_cols[1], class_cfg.hk2_header, style_sum_hk2),
        (sum_year_col, sum_tpl_cols[2], class_cfg.year_header, style_sum_year),
    ):
        cell = sheet.cell(4, col_idx, header_text)
        _apply_style(proto, cell)
        _apply_style(style_r5_sum, sheet.cell(5, col_idx))
        _set_col_width(col_idx, template_col)

    sheet.cell(1, 7, class_cfg.display_title)
    sheet.merge_cells(start_row=1, start_column=7, end_row=1, end_column=sum_year_col)
    sheet.cell(2, 7, class_cfg.cohort_label)
    sheet.merge_cells(start_row=2, start_column=7, end_row=2, end_column=sum_year_col)

    # Remove any leftover trailing template columns beyond sum_year_col (e.g. cols P..Q when fewer groups are rendered).
    if sheet.max_column > sum_year_col:
        sheet.delete_cols(sum_year_col + 1, sheet.max_column - sum_year_col)

    hk1_sum_letter = get_column_letter(sum_hk1_col)
    hk2_sum_letter = get_column_letter(sum_hk2_col)
    year_sum_letter = get_column_letter(sum_year_col)

    if value_mode == "formula":
        if hk1_start_col is not None and hk1_end_col is not None:
            sheet.cell(5, sum_hk1_col, f"=SUM({get_column_letter(hk1_start_col)}5:{get_column_letter(hk1_end_col)}5)")
        else:
            sheet.cell(5, sum_hk1_col, 0)
        if hk2_start_col is not None and hk2_end_col is not None:
            sheet.cell(5, sum_hk2_col, f"=SUM({get_column_letter(hk2_start_col)}5:{get_column_letter(hk2_end_col)}5)")
        else:
            sheet.cell(5, sum_hk2_col, 0)
        sheet.cell(5, sum_year_col, f"={hk1_sum_letter}5+{hk2_sum_letter}5")
    else:
        sheet.cell(5, sum_hk1_col, _decimal_to_excel_number(report.hk1_credits))
        sheet.cell(5, sum_hk2_col, _decimal_to_excel_number(report.hk2_credits))
        sheet.cell(5, sum_year_col, _decimal_to_excel_number(report.year_credits))

    effective_graded_courses = set(report.graded_courses)
    for stu_row in report.students:
        for c_code, cell in stu_row.course_cells.items():
            if cell.final_value is not None or cell.history_text:
                effective_graded_courses.add(c_code)

    def _has_graded_gpa_course(term_codes: list[str]) -> bool:
        return any(
            c in effective_graded_courses
            and report.course_types.get(c) != "pass_fail"
            and report.course_credits.get(c) is not None
            and report.course_credits[c] > 0
            for c in term_codes
        )

    hk1_active = _has_graded_gpa_course(class_cfg.hk1)
    hk2_active = _has_graded_gpa_course(class_cfg.hk2)

    for idx, stu in enumerate(report.students, start=1):
        row_num = 5 + idx
        base_values = [idx, stu.student_id, stu.full_name, stu.group_no, stu.class_label, stu.dob]
        for col_idx, val in enumerate(base_values, start=1):
            c = sheet.cell(row_num, col_idx, val)
            _apply_style(style_r6_base[col_idx - 1], c)

        student_col_cursor = 7
        for code, _group in course_order:
            left_col, right_col = student_col_cursor, student_col_cursor + 1
            student_col_cursor += 2
            if code is None:
                _apply_style(style_r6_l, sheet.cell(row_num, left_col, None))
                _apply_style(style_r6_r, sheet.cell(row_num, right_col, None))
                continue

            course_cell = stu.course_cells[code]

            left_c = sheet.cell(row_num, left_col, course_cell.history_text or None)
            _apply_style(style_r6_l, left_c)
            left_c.number_format = "@"

            right_val = course_cell.final_value
            if isinstance(right_val, Decimal):
                right_c = sheet.cell(row_num, right_col, float(right_val))
                _apply_style(style_r6_r, right_c)
                right_c.number_format = "0.0"
            else:
                right_c = sheet.cell(row_num, right_col, right_val)
                _apply_style(style_r6_r, right_c)

        if value_mode == "formula":
            def _build_gpa_formula(
                start_col: int | None,
                end_col: int | None,
                sum_letter: str,
                term_codes: list[str],
            ) -> object:
                if start_col is None or end_col is None:
                    return ""
                l_let, r_let = get_column_letter(start_col), get_column_letter(end_col)
                score_rng = f"{l_let}{row_num}:{r_let}{row_num}"
                credit_rng = f"{l_let}5:{r_let}5"
                if report.ungraded_policy == "exclude_from_denom":
                    return f'=IFERROR(SUMPRODUCT({score_rng},{credit_rng})/SUMIF({score_rng},">=0",{credit_rng}),"")'
                if report.ungraded_policy == "exclude_class_ungraded":
                    graded_credit_refs = [
                        f"{get_column_letter(course_columns[c][1])}5"
                        for c in term_codes
                        if (
                            c in effective_graded_courses
                            and c in course_columns
                            and report.course_types.get(c) != "pass_fail"
                        )
                    ]
                    if not graded_credit_refs:
                        return ""
                    denom_expr = (
                        graded_credit_refs[0]
                        if len(graded_credit_refs) == 1
                        else f"SUM({','.join(graded_credit_refs)})"
                    )
                    return f'=IFERROR(SUMPRODUCT({score_rng},{credit_rng})/{denom_expr},"")'
                return f'=IFERROR(SUMPRODUCT({score_rng},{credit_rng})/{sum_letter}5,"")'

            hk1_val = (
                _build_gpa_formula(hk1_start_col, hk1_end_col, hk1_sum_letter, class_cfg.hk1)
                if hk1_active
                else ""
            )
            hk2_val = (
                _build_gpa_formula(hk2_start_col, hk2_end_col, hk2_sum_letter, class_cfg.hk2)
                if hk2_active
                else ""
            )
            if hk1_active and hk2_active:
                year_start = hk1_start_col if hk1_start_col is not None else hk2_start_col
                year_end = hk2_end_col if hk2_end_col is not None else hk1_end_col
                year_val = _build_gpa_formula(
                    year_start, year_end, year_sum_letter, [*class_cfg.hk1, *class_cfg.hk2]
                )
            elif hk1_active:
                year_val = _build_gpa_formula(hk1_start_col, hk1_end_col, hk1_sum_letter, class_cfg.hk1)
            elif hk2_active:
                year_val = _build_gpa_formula(hk2_start_col, hk2_end_col, hk2_sum_letter, class_cfg.hk2)
            else:
                year_val = ""
        else:
            hk1_val = float(stu.hk1_gpa) if stu.hk1_gpa is not None else None
            hk2_val = float(stu.hk2_gpa) if stu.hk2_gpa is not None else None
            year_val = float(stu.year_gpa) if stu.year_gpa is not None else None

        for col_idx, val in ((sum_hk1_col, hk1_val), (sum_hk2_col, hk2_val), (sum_year_col, year_val)):
            c = sheet.cell(row_num, col_idx, val)
            _apply_style(style_r6_sum, c)
            c.number_format = "0.0"

    # Update AutoFilter dynamically on Row 5 (ĐVHT row, fixed above student data starting at Row 6)
    # so every course column and TBC HK1 / TBC HK2 / Cả năm columns have independent filter/sort arrows.
    last_student_row = max(5, 5 + len(report.students))
    sheet.auto_filter.ref = f"A5:{year_sum_letter}{last_student_row}"

    if report.students:
        numeric_final_cols: list[int] = []
        pass_fail_final_cols: list[int] = []
        for code, group in course_order:
            if code is None or code not in course_columns or code in blank_set:
                continue
            right_col = course_columns[code][1]
            if group in ("no_gpa", "hk1_no_gpa", "hk2_no_gpa") or report.course_types.get(code) == "pass_fail":
                pass_fail_final_cols.append(right_col)
            else:
                numeric_final_cols.append(right_col)
        _apply_failing_conditional_formatting(
            sheet,
            numeric_final_cols=numeric_final_cols,
            pass_fail_final_cols=pass_fail_final_cols,
            first_row=6,
            last_row=5 + len(report.students),
            pass_threshold=report.pass_threshold,
        )

    if output_cfg.include_audit_sheet:
        audit_sheet = workbook.create_sheet(title=common_messages.AUDIT_SHEET_NAME)
        audit_sheet.append(["STT", "Mức độ", "Mã lỗi", "Mã SV", "Mã môn", "Nội dung tiếng Việt", "Đã xử lý"])
        for idx, anomaly in enumerate(report.anomalies, start=1):
            audit_sheet.append(
                [
                    idx,
                    anomaly.get("severity", ""),
                    anomaly.get("issue_code", ""),
                    anomaly.get("student_id") or "",
                    anomaly.get("course_code") or "",
                    anomaly.get("message_vi", ""),
                    "Có" if anomaly.get("resolved") else "Chưa",
                ]
            )
        audit_sheet.auto_filter.ref = f"A1:G{max(1, 1 + len(report.anomalies))}"

    try:
        workbook.save(target_path)
    except Exception as exc:
        raise ExportError(
            exporter_messages.OUTPUT_WRITE_FAILED.format(path=target_path, detail=str(exc))
        ) from exc
    finally:
        workbook.close()

    if value_mode == "formula" and output_cfg.recalc_with_libreoffice:
        warning = _try_libreoffice_recalc(target_path)
        if warning:
            print(warning)

    return target_path
