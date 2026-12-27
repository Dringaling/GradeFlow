"""Grade aggregation, history formatting, student sorting, and Decimal GPA calculator."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
import sqlite3

from gradeflow.config import ClassConfig, CourseEntry, GpaConfig, HistoryColumnConfig
from gradeflow.db import (
    get_active_exam_records,
    list_all_anomalies,
    list_courses,
    list_imported_score_sheet_courses,
    list_manual_overrides,
    list_students,
)
from gradeflow.messages import exporter as exporter_messages

SPECIAL_STATUS_CODES = {
    "special_k": "K",
    "absent": "VT",
}


@dataclass(frozen=True)
class AttemptEntry:
    """Normalized exam attempt merged with any manual override."""

    exam_date: str
    attempt_no: int
    score_hp: Decimal | None
    score_raw_text: str | None
    status: str


@dataclass(frozen=True)
class CalculatedCourseCell:
    """Left-column history string and right-column final value for one student-course pair."""

    course_code: str
    history_text: str
    final_value: Decimal | str | None


@dataclass(frozen=True)
class CalculatedStudentRow:
    """Aggregated output row for one student."""

    student_id: str
    full_name: str
    group_no: str | None
    class_label: str | None
    dob: str | None
    course_cells: dict[str, CalculatedCourseCell]
    hk1_gpa: Decimal | None
    hk2_gpa: Decimal | None
    year_gpa: Decimal | None


@dataclass
class ClassReport:
    """Complete aggregated report passed from calculator to exporter."""

    class_config: ClassConfig
    course_labels: dict[str, str]
    course_credits: dict[str, Decimal | None]
    hk1_credits: Decimal
    hk2_credits: Decimal
    year_credits: Decimal
    students: list[CalculatedStudentRow] = field(default_factory=list)
    anomalies: list[dict[str, object]] = field(default_factory=list)
    ungraded_policy: str = "treat_as_zero"
    graded_courses: set[str] = field(default_factory=set)
    course_types: dict[str, str] = field(default_factory=dict)
    pass_threshold: Decimal = Decimal("4.0")
    unconfigured_courses: set[str] = field(default_factory=set)


def round_half_up(value: Decimal, decimals: int) -> Decimal:
    """Round a Decimal value using ROUND_HALF_UP to the requested decimal places.

    Input:
        value: Decimal value to round.
        decimals: Number of fractional digits.
    Output:
        Rounded Decimal value.
    """
    quantize_unit = Decimal("1").scaleb(-decimals)
    return value.quantize(quantize_unit, rounding=ROUND_HALF_UP)


def _format_attempt_token(
    attempt: AttemptEntry,
    decimal_separator: str,
    *,
    is_pass_fail: bool = False,
    pass_threshold: Decimal = Decimal("4.0"),
) -> str:
    """Format a single exam attempt for display in the left-hand history column."""
    if attempt.status == "pass_dk":
        return "Đ"
    if attempt.status == "fail_dk":
        return "KĐ"
    if attempt.score_hp is not None:
        rounded = round_half_up(attempt.score_hp, 1)
        if is_pass_fail:
            return "Đ" if rounded >= pass_threshold else "KĐ"
        return f"{rounded}".replace(".", decimal_separator)
    if attempt.status in SPECIAL_STATUS_CODES:
        return attempt.score_raw_text or SPECIAL_STATUS_CODES[attempt.status]
    return attempt.score_raw_text or ""


def _resolve_credits(
    course_code: str,
    class_config: ClassConfig,
    catalog: dict[str, CourseEntry],
    db_courses: dict[str, sqlite3.Row],
) -> Decimal | None:
    """Resolve credits using priority: credit_overrides > courses.toml > DB courses table."""
    if course_code in class_config.credit_overrides:
        return Decimal(str(class_config.credit_overrides[course_code]))
    if course_code in catalog and catalog[course_code].credits is not None:
        return Decimal(str(catalog[course_code].credits))
    if course_code in db_courses and db_courses[course_code]["credits"] is not None:
        return Decimal(str(db_courses[course_code]["credits"]))
    return None


def _semester_has_graded_gpa_course(
    course_codes: list[str],
    course_credits: dict[str, Decimal | None],
    graded_courses: set[str],
) -> bool:
    """Return True when at least one GPA-counted course in the semester has imported grades."""
    for code in course_codes:
        credits = course_credits.get(code)
        if credits is not None and credits > 0 and code in graded_courses:
            return True
    return False


def _compute_gpa(
    course_codes: list[str],
    course_cells: dict[str, CalculatedCourseCell],
    course_credits: dict[str, Decimal | None],
    gpa_cfg: GpaConfig,
    *,
    graded_courses: set[str] | None = None,
) -> Decimal | None:
    """Compute weighted GPA across the given course list using Decimal and ROUND_HALF_UP."""
    numerator = Decimal("0")
    denominator = Decimal("0")
    for code in course_codes:
        credits = course_credits.get(code)
        if credits is None or credits <= 0:
            continue
        final_val = course_cells[code].final_value
        if isinstance(final_val, Decimal):
            numerator += final_val * credits
            denominator += credits
        elif gpa_cfg.ungraded_policy == "treat_as_zero":
            denominator += credits
        elif gpa_cfg.ungraded_policy == "exclude_class_ungraded":
            if graded_courses is not None and code in graded_courses:
                denominator += credits
    if denominator <= 0:
        return None
    return round_half_up(numerator / denominator, gpa_cfg.round_gpa_decimals)


def _student_sort_key(row: sqlite3.Row) -> tuple[str, str, str]:
    """Simple Vietnamese string sort key: group_no -> full_name -> student_id."""
    return (
        str(row["group_no"] or ""),
        str(row["full_name"] or "").lower(),
        str(row["student_id"]),
    )


def calculate_class_report(
    conn: sqlite3.Connection,
    class_config: ClassConfig,
    catalog: dict[str, CourseEntry],
    *,
    history_cfg: HistoryColumnConfig,
    gpa_cfg: GpaConfig,
    roster_filter_ids: set[str] | None = None,
) -> ClassReport:
    """Aggregate SQLite exam records and manual overrides into a ClassReport.

    Input:
        conn: Open SQLite connection for the class.
        class_config: Class curriculum and credit overrides.
        catalog: Loaded courses.toml catalog.
        history_cfg: History column formatting rules.
        gpa_cfg: GPA rounding and special-status policy rules.
        roster_filter_ids: Optional set of allowed student_ids when filter_by_roster is enabled.
    Output:
        ClassReport ready for export_class_report.
    """
    db_courses = list_courses(conn)
    all_courses = [*class_config.hk1, *class_config.hk2]

    course_labels: dict[str, str] = {}
    course_credits: dict[str, Decimal | None] = {}
    course_types: dict[str, str] = {}
    course_thresholds: dict[str, Decimal] = {}
    unconfigured_courses: set[str] = set()
    default_threshold = Decimal(str(gpa_cfg.pass_threshold))
    for code in all_courses:
        if code in catalog:
            course_labels[code] = (
                catalog[code].output_alias
                or catalog[code].display_name
                or catalog[code].official_name
            )
            course_types[code] = catalog[code].score_type
            course_thresholds[code] = (
                Decimal(str(catalog[code].pass_threshold))
                if catalog[code].pass_threshold is not None
                else default_threshold
            )
        elif code in db_courses:
            course_labels[code] = str(db_courses[code]["display_name"])
            course_types[code] = str(db_courses[code]["score_type"])
            course_thresholds[code] = default_threshold
        else:
            course_labels[code] = code
            course_types[code] = "numeric"
            course_thresholds[code] = default_threshold
            unconfigured_courses.add(code)

        if course_types[code] == "pass_fail":
            course_credits[code] = None
        else:
            course_credits[code] = _resolve_credits(code, class_config, catalog, db_courses)

    hk1_credits = sum(
        (course_credits[c] for c in class_config.hk1 if course_credits.get(c) is not None),
        Decimal("0"),
    )
    hk2_credits = sum(
        (course_credits[c] for c in class_config.hk2 if course_credits.get(c) is not None),
        Decimal("0"),
    )
    year_credits = hk1_credits + hk2_credits

    # Group active exam records by (student_id, course_code).
    attempts_map: dict[tuple[str, str], list[AttemptEntry]] = {}
    for rec in get_active_exam_records(conn, class_config.class_key):
        key = (str(rec["student_id"]), str(rec["course_code"]))
        score_hp = Decimal(str(rec["score_hp"])) if rec["score_hp"] is not None else None
        attempts_map.setdefault(key, []).append(
            AttemptEntry(
                exam_date=str(rec["exam_date"] or ""),
                attempt_no=int(rec["attempt_no"]),
                score_hp=score_hp,
                score_raw_text=rec["score_raw_text"],
                status=str(rec["status"]),
            )
        )

    # Apply manual_overrides on top of exam_records without mutating DB history.
    for ov in list_manual_overrides(conn, class_config.class_key):
        key = (str(ov["student_id"]), str(ov["course_code"]))
        attempt_no = int(ov["attempt_no"])
        ov_score = Decimal(str(ov["override_score"])) if ov["override_score"] is not None else None
        ov_status = str(ov["override_status"] or ("passed" if ov_score is not None else "other"))
        raw_text = "K" if ov_status == "special_k" else None
        entry_list = attempts_map.setdefault(key, [])
        replaced = False
        for idx, existing in enumerate(entry_list):
            if existing.attempt_no == attempt_no:
                entry_list[idx] = AttemptEntry(
                    exam_date=existing.exam_date,
                    attempt_no=attempt_no,
                    score_hp=ov_score,
                    score_raw_text=raw_text or existing.score_raw_text,
                    status=ov_status,
                )
                replaced = True
                break
        if not replaced:
            entry_list.append(
                AttemptEntry(
                    exam_date="",
                    attempt_no=attempt_no,
                    score_hp=ov_score,
                    score_raw_text=raw_text,
                    status=ov_status,
                )
            )

    # Track which courses have an imported score sheet (source of truth for exclude_class_ungraded).
    graded_courses = list_imported_score_sheet_courses(conn, class_config.class_key)
    for _student_id, course_code in attempts_map:
        graded_courses.add(course_code)

    anomalies_list = [dict(row) for row in list_all_anomalies(conn, class_config.class_key)]
    student_rows = list_students(conn)
    if class_config.filter_by_roster and roster_filter_ids is not None:
        student_rows = [row for row in student_rows if str(row["student_id"]) in roster_filter_ids]
    student_rows.sort(key=_student_sort_key)

    calculated_students: list[CalculatedStudentRow] = []
    for stu in student_rows:
        student_id = str(stu["student_id"])
        cells: dict[str, CalculatedCourseCell] = {}

        for code in all_courses:
            attempts = sorted(
                attempts_map.get((student_id, code), []),
                key=lambda item: (item.exam_date, item.attempt_no),
            )
            is_pf = course_types[code] == "pass_fail"
            threshold = course_thresholds[code]
            has_special = any(item.status in SPECIAL_STATUS_CODES for item in attempts)
            tokens = [
                tok
                for tok in (
                    _format_attempt_token(
                        a,
                        history_cfg.decimal_separator,
                        is_pass_fail=is_pf,
                        pass_threshold=threshold,
                    )
                    for a in attempts
                )
                if tok
            ]
            # Show left-hand history when >=2 attempts OR special code present, even on 1 attempt.
            should_show_history = (
                len(attempts) >= 2
                or has_special
                or (history_cfg.show_when_single_attempt and len(attempts) == 1)
            )
            history_text = history_cfg.separator.join(tokens) if should_show_history else ""

            final_value: Decimal | str | None = None
            if is_pf:
                has_pass = any(
                    a.status == "pass_dk"
                    or (a.score_hp is not None and round_half_up(a.score_hp, 1) >= threshold)
                    for a in attempts
                )
                has_fail = any(
                    a.status == "fail_dk"
                    or (a.score_hp is not None and round_half_up(a.score_hp, 1) < threshold)
                    for a in attempts
                )
                if has_pass:
                    final_value = "Đ"
                elif has_fail:
                    final_value = "KĐ"
            else:
                numeric_scores = [a.score_hp for a in attempts if a.score_hp is not None]
                if numeric_scores:
                    final_value = round_half_up(max(numeric_scores), 1)
                elif has_special:
                    if gpa_cfg.special_k_policy == "zero_in_gpa":
                        final_value = Decimal("0.0")
                    else:
                        final_value = None
                        code_label = next(
                            (a.score_raw_text or SPECIAL_STATUS_CODES[a.status] for a in attempts if a.status in SPECIAL_STATUS_CODES),
                            "K",
                        )
                        anomalies_list.append(
                            {
                                "student_id": student_id,
                                "course_code": code,
                                "severity": "warning",
                                "issue_code": "special_k_excluded",
                                "message_vi": exporter_messages.SPECIAL_K_EXCLUDED_WARNING.format(
                                    student_id=student_id,
                                    code=code_label,
                                    course_code=code,
                                ),
                                "resolved": 0,
                            }
                        )

            cells[code] = CalculatedCourseCell(
                course_code=code,
                history_text=history_text,
                final_value=final_value,
            )

        hk1_active = _semester_has_graded_gpa_course(
            class_config.hk1, course_credits, graded_courses
        )
        hk2_active = _semester_has_graded_gpa_course(
            class_config.hk2, course_credits, graded_courses
        )
        hk1_gpa = (
            _compute_gpa(class_config.hk1, cells, course_credits, gpa_cfg, graded_courses=graded_courses)
            if hk1_active
            else None
        )
        hk2_gpa = (
            _compute_gpa(class_config.hk2, cells, course_credits, gpa_cfg, graded_courses=graded_courses)
            if hk2_active
            else None
        )
        active_year_courses = [
            *(class_config.hk1 if hk1_active else []),
            *(class_config.hk2 if hk2_active else []),
        ]
        year_gpa = (
            _compute_gpa(active_year_courses, cells, course_credits, gpa_cfg, graded_courses=graded_courses)
            if active_year_courses
            else None
        )

        calculated_students.append(
            CalculatedStudentRow(
                student_id=student_id,
                full_name=str(stu["full_name"]),
                group_no=stu["group_no"],
                class_label=stu["class_label"],
                dob=stu["dob"],
                course_cells=cells,
                hk1_gpa=hk1_gpa,
                hk2_gpa=hk2_gpa,
                year_gpa=year_gpa,
            )
        )

    return ClassReport(
        class_config=class_config,
        course_labels=course_labels,
        course_credits=course_credits,
        hk1_credits=hk1_credits,
        hk2_credits=hk2_credits,
        year_credits=year_credits,
        students=calculated_students,
        anomalies=anomalies_list,
        ungraded_policy=gpa_cfg.ungraded_policy,
        graded_courses=graded_courses,
        course_types=course_types,
        pass_threshold=default_threshold,
        unconfigured_courses=unconfigured_courses,
    )
