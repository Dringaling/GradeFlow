"""Decoupled 3-stage import pipeline: detect_conflicts -> resolve_conflicts -> apply_import_plan."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
import sqlite3

from gradeflow.config import (
    CourseEntry,
    load_courses_catalog,
    save_courses_catalog,
)
from gradeflow.db import (
    deactivate_exam_record,
    get_active_exam_records,
    has_imported_sha256,
    insert_anomaly,
    insert_exam_record,
    insert_import_batch,
    transaction,
    upsert_course,
    upsert_student,
    utc_now_iso,
)
from gradeflow.errors import ImportError_, UserCancelledError
from gradeflow.messages import importer as importer_messages
from gradeflow.parsers import is_temp_office_file, normalize_match_key
from gradeflow.parsers.roster import RosterStudent
from gradeflow.parsers.score_sheet import ParsedExamRow, ParsedScoreSheet, parse_score_sheet

VALID_RESOLUTION_ACTIONS = frozenset(
    {"accept_new", "keep_old", "skip", "keep_as_next_attempt"}
)


@dataclass(frozen=True)
class ConflictItem:
    """One per-student duplicate/regrade conflict requiring user confirmation."""

    conflict_id: str
    kind: str  # 'regrade_or_reexport' | 'different_exam_session'
    student_id: str
    full_name: str
    course_code: str
    attempt_no: int
    existing_record_id: int
    existing_score: float | None
    existing_status: str
    existing_exam_date: str | None
    existing_academic_year: str | None
    existing_file_name: str
    existing_system_calc_at: str | None
    existing_exported_at: str | None
    incoming_sheet_index: int
    incoming_row: ParsedExamRow
    incoming_exam_date: str | None
    incoming_academic_year: str
    incoming_file_name: str
    incoming_system_calc_at: str | None
    incoming_exported_at: str | None
    message_vi: str


@dataclass(frozen=True)
class PendingInsert:
    """One exam row queued for insertion without conflict."""

    sheet_index: int
    row: ParsedExamRow


@dataclass(frozen=True)
class PendingAnomaly:
    """One anomaly message queued to be persisted inside apply_import_plan."""

    sheet_index: int | None
    student_id: str | None
    course_code: str | None
    severity: str
    issue_code: str
    message_vi: str


@dataclass
class ImportPlan:
    """Read-only plan produced by detect_conflicts before any user prompting or DB write."""

    class_key: str
    files_to_import: list[ParsedScoreSheet] = field(default_factory=list)
    files_skipped: int = 0
    inserts: list[PendingInsert] = field(default_factory=list)
    conflicts: list[ConflictItem] = field(default_factory=list)
    anomalies: list[PendingAnomaly] = field(default_factory=list)
    roster_students: list[RosterStudent] = field(default_factory=list)
    catalog: dict[str, CourseEntry] = field(default_factory=dict)


@dataclass
class ResolvedPlan:
    """Confirmed import plan ready to commit inside one atomic SQLite transaction."""

    plan: ImportPlan
    decisions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ImportSummary:
    """Counts summarizing the outcome of apply_import_plan."""

    files_imported: int
    files_skipped: int
    records_inserted: int
    records_deactivated: int
    anomalies_logged: int


ConflictResolver = Callable[[list[ConflictItem]], dict[str, str] | None]


@dataclass(frozen=True)
class InputCourseUsage:
    """Course code usage scanned across all classes' input/ directories."""

    used_by_classes: dict[str, set[str]] = field(default_factory=dict)
    unreadable_files: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class CourseCodeConflict:
    """Conflict when an incoming sheet reuses an existing course_code with a different official_name."""

    course_code: str
    existing_official_name: str
    incoming_official_name: str
    existing_credits: float | None
    suggested_credits: float | None
    suggested_example_name: str | None
    affected_classes: tuple[str, ...]
    unreadable_files: tuple[tuple[str, str], ...]
    default_confirm: bool
    incoming_score_type: str


CatalogConflictResolver = Callable[[CourseCodeConflict], bool | None]


def scan_input_course_usage(
    input_dir: Path,
    *,
    exclude_class_key: str | None = None,
    verify_component_formula: bool = True,
    score_decimals: int = 1,
) -> InputCourseUsage:
    """Scan all class folders under input/ to determine which course_codes are in use.

    Skips temp Office files (~$, .~), nested subdirectories (e.g. output_example/),
    and exclude_class_key. Any unreadable .xlsx file is skipped and recorded in
    unreadable_files so callers can warn the user and fail safe (default NO).
    """
    used_by_classes: dict[str, set[str]] = {}
    unreadable_files: list[tuple[str, str]] = []
    if not input_dir.is_dir():
        return InputCourseUsage(used_by_classes=used_by_classes, unreadable_files=unreadable_files)

    for class_dir in sorted(input_dir.iterdir()):
        if not class_dir.is_dir():
            continue
        if exclude_class_key is not None and class_dir.name == exclude_class_key:
            continue
        for xlsx_path in sorted(class_dir.glob("*.xlsx")):
            if not xlsx_path.is_file() or is_temp_office_file(xlsx_path):
                continue
            try:
                sheet = parse_score_sheet(
                    xlsx_path,
                    verify_component_formula=verify_component_formula,
                    score_decimals=score_decimals,
                )
            except Exception:
                unreadable_files.append((class_dir.name, xlsx_path.name))
                continue
            code = sheet.course_code.strip()
            if code:
                used_by_classes.setdefault(code, set()).add(class_dir.name)
    return InputCourseUsage(used_by_classes=used_by_classes, unreadable_files=unreadable_files)


def validate_batch_course_identities(
    class_key: str,
    parsed_sheets: list[ParsedScoreSheet],
) -> None:
    """Raise ImportError_ if two sheets in one class batch reuse a course_code with different names."""
    seen: dict[str, tuple[str, str, str]] = {}  # code -> (norm_name, raw_name, file_name)
    for sheet in parsed_sheets:
        code = sheet.course_code.strip()
        sheet_name = sheet.official_name.strip()
        if not code or not sheet_name:
            continue
        sheet_norm = normalize_match_key(sheet_name)
        if code in seen:
            prev_norm, prev_name, prev_file = seen[code]
            if sheet_norm != prev_norm:
                raise ImportError_(
                    importer_messages.BATCH_SAME_CODE_DIFFERENT_NAME.format(
                        class_key=class_key,
                        course_code=code,
                        first_name=prev_name,
                        second_name=sheet_name,
                        first_file=prev_file,
                        second_file=sheet.file_name,
                    )
                )
        else:
            seen[code] = (sheet_norm, sheet_name, sheet.file_name)


def sync_courses_catalog_from_sheets(
    catalog_path: Path,
    parsed_sheets: list[ParsedScoreSheet],
    *,
    classes_dir: Path | None = None,  # noqa: ARG001 - kept for backward call signature; never mutated
    input_dir: Path | None = None,
    active_class_key: str | None = None,
    conflict_resolver: CatalogConflictResolver | None = None,
    suggested_credits_by_code: dict[str, tuple[float | None, str | None]] | None = None,
    verify_component_formula: bool = True,
    score_decimals: int = 1,
    now_iso: str | None = None,
) -> tuple[dict[str, CourseEntry], list[str]]:
    """Sync courses.toml using course_code as the sole unique identifier.

    - Same official_name under a different course_code creates a separate entry (never deletes/renames).
    - Never mutates any config/classes/*.toml file (no stale rename, no placeholder promotion).
    - Same course_code with a different normalized official_name requires confirmation:
      4a clean -> default True; 4a with unreadable input files or 4b (other classes in use) -> default False.
      Declining/cancelling raises UserCancelledError without modifying courses.toml.
    - Updates last_used (ISO 8601 UTC) for all imported codes and persists only when dirty.
    """
    validate_batch_course_identities(active_class_key or "", parsed_sheets)
    catalog = load_courses_catalog(catalog_path) if catalog_path.exists() else {}
    timestamp = now_iso or utc_now_iso()
    changes: list[str] = []

    # Collect unique incoming courses while preserving order.
    incoming_by_code: dict[str, ParsedScoreSheet] = {}
    for sheet in parsed_sheets:
        code = sheet.course_code.strip()
        sheet_name = sheet.official_name.strip()
        if code and sheet_name and code not in incoming_by_code:
            incoming_by_code[code] = sheet

    # Pass 1: Detect same-code / different-normalized-name conflicts before any mutation.
    # Ignore fallback names where parse_score_sheet defaulted official_name to course_code.
    mismatched_codes: list[str] = []
    for code, sheet in incoming_by_code.items():
        if code not in catalog:
            continue
        existing = catalog[code]
        sheet_norm = normalize_match_key(sheet.official_name)
        if sheet_norm == normalize_match_key(code):
            continue
        if normalize_match_key(existing.official_name) != sheet_norm:
            mismatched_codes.append(code)

    approved_replacements: dict[str, CourseCodeConflict] = {}
    if mismatched_codes:
        usage = (
            scan_input_course_usage(
                input_dir,
                exclude_class_key=active_class_key,
                verify_component_formula=verify_component_formula,
                score_decimals=score_decimals,
            )
            if input_dir is not None and input_dir.is_dir()
            else InputCourseUsage()
        )
        unreadable_tuple = tuple(usage.unreadable_files)
        if unreadable_tuple:
            formatted_files = ", ".join(f"{cls}/{fname}" for cls, fname in unreadable_tuple)
            changes.append(
                importer_messages.CATALOG_UNREADABLE_INPUT_WARNING.format(
                    count=len(unreadable_tuple),
                    files=formatted_files,
                )
            )
        for code in mismatched_codes:
            existing = catalog[code]
            sheet = incoming_by_code[code]
            affected = tuple(sorted(usage.used_by_classes.get(code, set())))
            suggested_credits: float | None = None
            suggested_ex_name: str | None = None
            if suggested_credits_by_code and code in suggested_credits_by_code:
                suggested_credits, suggested_ex_name = suggested_credits_by_code[code]
            conflict = CourseCodeConflict(
                course_code=code,
                existing_official_name=existing.official_name,
                incoming_official_name=sheet.official_name.strip(),
                existing_credits=existing.credits,
                suggested_credits=suggested_credits,
                suggested_example_name=suggested_ex_name,
                affected_classes=affected,
                unreadable_files=unreadable_tuple,
                default_confirm=(not affected and not unreadable_tuple),
                incoming_score_type=sheet.score_type,
            )
            if conflict_resolver is not None:
                accepted = conflict_resolver(conflict)
            else:
                accepted = conflict.default_confirm
            if not accepted:
                raise UserCancelledError()
            approved_replacements[code] = conflict

    # Pass 2: Apply updates cleanly in memory and persist only if dirty.
    dirty = False
    for code, sheet in incoming_by_code.items():
        sheet_name = sheet.official_name.strip()
        if code not in catalog:
            catalog[code] = CourseEntry(
                course_code=code,
                official_name=sheet_name,
                display_name=sheet_name,
                aliases=[sheet_name],
                credits=None,
                score_type=sheet.score_type,
                is_gpa_counted=(sheet.score_type == "numeric"),
                pass_threshold=None,
                output_alias=None,
                last_used=timestamp,
            )
            changes.append(importer_messages.CATALOG_ADDED_NEW.format(code=code, name=sheet_name))
            dirty = True
        elif code in approved_replacements:
            conflict = approved_replacements[code]
            catalog[code] = CourseEntry(
                course_code=code,
                official_name=sheet_name,
                display_name=sheet_name,
                aliases=[sheet_name],
                credits=None,
                score_type=sheet.score_type,
                is_gpa_counted=(sheet.score_type == "numeric"),
                pass_threshold=None,
                output_alias=None,
                last_used=timestamp,
            )
            changes.append(
                importer_messages.CATALOG_REPLACED_CODE.format(
                    code=code,
                    old_name=conflict.existing_official_name,
                    new_name=sheet_name,
                )
            )
            if conflict.affected_classes:
                changes.append(
                    importer_messages.CATALOG_REPLACED_AFFECTED_CLASSES.format(
                        code=code,
                        classes=", ".join(conflict.affected_classes),
                    )
                )
            dirty = True
        else:
            entry = catalog[code]
            if entry.last_used != timestamp:
                entry.last_used = timestamp
                dirty = True

    if dirty:
        save_courses_catalog(catalog_path, catalog)
    return catalog, changes


def _format_score_or_status(score_value: float | None, status: str) -> str:
    """Format a score or status code for Vietnamese conflict diffs."""
    return str(score_value) if score_value is not None else status


def _row_matches_existing(existing_row: sqlite3.Row, incoming_row: ParsedExamRow) -> bool:
    """Return True when incoming numeric score and status match the existing DB row."""
    incoming_score = float(incoming_row.score_hp) if incoming_row.score_hp is not None else None
    existing_score = float(existing_row["score_hp"]) if existing_row["score_hp"] is not None else None
    return existing_score == incoming_score and str(existing_row["status"]) == incoming_row.status


def detect_conflicts(
    conn: sqlite3.Connection,
    class_key: str,
    parsed_sheets: list[ParsedScoreSheet],
    *,
    roster_students: list[RosterStudent] | None = None,
    catalog: dict[str, CourseEntry] | None = None,
) -> ImportPlan:
    """Inspect parsed sheets against existing active DB rows without modifying SQLite.

    Input:
        conn: Open SQLite connection (read-only queries only).
        class_key: Class directory key.
        parsed_sheets: Parsed score sheets to evaluate.
        roster_students: Optional roster rows to upsert with priority=30.
        catalog: Optional courses.toml entries for course metadata defaults.
    Output:
        ImportPlan containing files_to_import, inserts, conflicts, and queued anomalies.
    """
    plan = ImportPlan(
        class_key=class_key,
        roster_students=list(roster_students or []),
        catalog=dict(catalog or {}),
    )

    active_rows = get_active_exam_records(conn, class_key)
    active_by_key: dict[tuple[str, str, int], list[sqlite3.Row]] = {}
    for row in active_rows:
        lookup_key = (str(row["student_id"]), str(row["course_code"]), int(row["attempt_no"]))
        active_by_key.setdefault(lookup_key, []).append(row)

    # Track seen rows across sheets in the same batch so intra-batch duplicates are caught too.
    batch_seen: dict[tuple[str, str, int], tuple[int, ParsedScoreSheet, ParsedExamRow]] = {}
    conflict_counter = 0

    for sheet in parsed_sheets:
        if has_imported_sha256(conn, class_key, "score_sheet", sheet.file_sha256):
            plan.files_skipped += 1
            continue

        sheet_index = len(plan.files_to_import)
        plan.files_to_import.append(sheet)

        for warning in sheet.warnings:
            plan.anomalies.append(
                PendingAnomaly(
                    sheet_index=sheet_index,
                    student_id=warning.student_id,
                    course_code=warning.course_code,
                    severity=warning.severity,
                    issue_code=warning.issue_code,
                    message_vi=warning.message_vi,
                )
            )

        for record in sheet.records:
            lookup_key = (record.student_id, sheet.course_code, sheet.attempt_no)
            existing_list = active_by_key.get(lookup_key, [])

            if existing_list:
                existing = existing_list[-1]
                same_date = (existing["exam_date"] or "") == (sheet.exam_date or "")
                same_year = (existing["academic_year"] or "") == (sheet.academic_year or "")

                if _row_matches_existing(existing, record) and same_date:
                    display_val = _format_score_or_status(
                        float(record.score_hp) if record.score_hp is not None else None,
                        record.status,
                    )
                    plan.anomalies.append(
                        PendingAnomaly(
                            sheet_index=sheet_index,
                            student_id=record.student_id,
                            course_code=sheet.course_code,
                            severity="info",
                            issue_code="duplicate_identical",
                            message_vi=importer_messages.DUPLICATE_IDENTICAL_RECORD.format(
                                student_id=record.student_id,
                                course_code=sheet.course_code,
                                attempt_no=sheet.attempt_no,
                                display_value=display_val,
                                exam_date=sheet.exam_date or "?",
                            ),
                        )
                    )
                    continue

                conflict_counter += 1
                old_val = _format_score_or_status(
                    float(existing["score_hp"]) if existing["score_hp"] is not None else None,
                    str(existing["status"]),
                )
                new_val = _format_score_or_status(
                    float(record.score_hp) if record.score_hp is not None else None,
                    record.status,
                )
                is_same_session = same_date or (
                    existing["object_code"] == sheet.object_code and same_year
                )
                kind = "regrade_or_reexport" if is_same_session else "different_exam_session"
                message_vi = (
                    importer_messages.CONFLICT_REGRADE.format(
                        student_id=record.student_id,
                        full_name=record.full_name,
                        course_code=sheet.course_code,
                        attempt_no=sheet.attempt_no,
                        old_value=old_val,
                        new_value=new_val,
                    )
                    if is_same_session
                    else importer_messages.CONFLICT_DIFFERENT_SESSION.format(
                        student_id=record.student_id,
                        full_name=record.full_name,
                        course_code=sheet.course_code,
                        attempt_no=sheet.attempt_no,
                        old_date=existing["exam_date"] or "?",
                        old_value=old_val,
                        new_date=sheet.exam_date or "?",
                        new_value=new_val,
                    )
                )
                plan.conflicts.append(
                    ConflictItem(
                        conflict_id=f"c{conflict_counter}",
                        kind=kind,
                        student_id=record.student_id,
                        full_name=record.full_name,
                        course_code=sheet.course_code,
                        attempt_no=sheet.attempt_no,
                        existing_record_id=int(existing["record_id"]),
                        existing_score=(
                            float(existing["score_hp"]) if existing["score_hp"] is not None else None
                        ),
                        existing_status=str(existing["status"]),
                        existing_exam_date=existing["exam_date"],
                        existing_academic_year=existing["academic_year"],
                        existing_file_name=str(existing["file_name"]),
                        existing_system_calc_at=existing["system_calc_at"],
                        existing_exported_at=existing["exported_at"],
                        incoming_sheet_index=sheet_index,
                        incoming_row=record,
                        incoming_exam_date=sheet.exam_date,
                        incoming_academic_year=sheet.academic_year,
                        incoming_file_name=sheet.file_name,
                        incoming_system_calc_at=sheet.system_calc_at,
                        incoming_exported_at=sheet.exported_at,
                        message_vi=message_vi,
                    )
                )
                continue

            if lookup_key in batch_seen:
                _, prev_sheet, prev_row = batch_seen[lookup_key]
                prev_score = float(prev_row.score_hp) if prev_row.score_hp is not None else None
                curr_score = float(record.score_hp) if record.score_hp is not None else None
                if prev_score == curr_score and prev_row.status == record.status and prev_sheet.exam_date == sheet.exam_date:
                    plan.anomalies.append(
                        PendingAnomaly(
                            sheet_index=sheet_index,
                            student_id=record.student_id,
                            course_code=sheet.course_code,
                            severity="info",
                            issue_code="duplicate_identical",
                            message_vi=importer_messages.DUPLICATE_IDENTICAL_RECORD.format(
                                student_id=record.student_id,
                                course_code=sheet.course_code,
                                attempt_no=sheet.attempt_no,
                                display_value=_format_score_or_status(curr_score, record.status),
                                exam_date=sheet.exam_date or "?",
                            ),
                        )
                    )
                    continue

            batch_seen[lookup_key] = (sheet_index, sheet, record)
            plan.inserts.append(PendingInsert(sheet_index=sheet_index, row=record))

    return plan


def resolve_conflicts(
    plan: ImportPlan,
    resolver: ConflictResolver,
) -> ResolvedPlan | None:
    """Resolve conflicts outside any SQLite transaction; return None on user cancel.

    Input:
        plan: ImportPlan from detect_conflicts.
        resolver: Callback receiving all ConflictItem entries and returning a mapping
            of conflict_id -> action ('accept_new'|'keep_old'|'skip'|'keep_as_next_attempt').
    Output:
        ResolvedPlan ready for apply_import_plan, or None if cancelled (Esc/Ctrl-C).
    """
    if not plan.conflicts:
        return ResolvedPlan(plan=plan, decisions={})

    try:
        decisions = resolver(plan.conflicts)
    except UserCancelledError:
        return None

    if decisions is None:
        return None

    for conflict in plan.conflicts:
        action = decisions.get(conflict.conflict_id, "skip")
        if action not in VALID_RESOLUTION_ACTIONS:
            raise ImportError_(importer_messages.INVALID_RESOLUTION_ACTION.format(action=action))

    return ResolvedPlan(plan=plan, decisions=dict(decisions))


def apply_import_plan(conn: sqlite3.Connection, resolved: ResolvedPlan) -> ImportSummary:
    """Atomically write batches, students, courses, records, and anomalies in one transaction.

    Input:
        conn: Open SQLite connection.
        resolved: Confirmed ResolvedPlan from resolve_conflicts.
    Output:
        ImportSummary with counts of committed changes.
    """
    plan = resolved.plan
    batch_ids: dict[int, int] = {}
    records_inserted = 0
    records_deactivated = 0
    anomalies_logged = 0

    with transaction(conn):
        for student in plan.roster_students:
            upsert_student(
                conn,
                student.student_id,
                student.full_name,
                dob=student.dob,
                group_no=student.group_no,
                class_label=student.class_label,
                cohort=student.cohort,
                source_priority=30,
            )

        for sheet_index, sheet in enumerate(plan.files_to_import):
            batch_id = insert_import_batch(
                conn,
                class_key=plan.class_key,
                file_role="score_sheet",
                file_name=sheet.file_name,
                file_sha256=sheet.file_sha256,
                object_code=sheet.object_code,
                course_code=sheet.course_code,
                academic_year=sheet.academic_year,
                class_code=sheet.class_code,
                extra_tags=sheet.extra_tags,
                exam_date=sheet.exam_date,
                attempt_no=sheet.attempt_no,
                system_calc_at=sheet.system_calc_at,
                exported_at=sheet.exported_at,
            )
            batch_ids[sheet_index] = batch_id

            catalog_entry = plan.catalog.get(sheet.course_code)
            upsert_course(
                conn,
                sheet.course_code,
                catalog_entry.official_name if catalog_entry else sheet.official_name,
                catalog_entry.display_name if catalog_entry else sheet.official_name,
                catalog_entry.credits if catalog_entry else None,
                catalog_entry.score_type if catalog_entry else sheet.score_type,
                catalog_entry.is_gpa_counted if catalog_entry else (sheet.score_type == "numeric"),
            )

        for pending in plan.inserts:
            sheet = plan.files_to_import[pending.sheet_index]
            batch_id = batch_ids[pending.sheet_index]
            row = pending.row
            upsert_student(
                conn,
                row.student_id,
                row.full_name,
                group_no=row.group_no,
                class_label=row.class_label,
                cohort=row.cohort,
                source_priority=10,
            )
            insert_exam_record(
                conn,
                batch_id=batch_id,
                class_key=plan.class_key,
                student_id=row.student_id,
                course_code=sheet.course_code,
                attempt_no=sheet.attempt_no,
                exam_date=sheet.exam_date,
                score_ck=float(row.score_ck) if row.score_ck is not None else None,
                score_th=float(row.score_th) if row.score_th is not None else None,
                score_hp=float(row.score_hp) if row.score_hp is not None else None,
                score_raw_text=row.score_raw_text,
                letter_grade=row.letter_grade,
                status=row.status,
                note=row.note,
                is_active=1,
            )
            records_inserted += 1

        for conflict in plan.conflicts:
            action = resolved.decisions.get(conflict.conflict_id, "skip")
            if action in ("keep_old", "skip"):
                if action == "skip":
                    insert_anomaly(
                        conn,
                        batch_id=batch_ids[conflict.incoming_sheet_index],
                        class_key=plan.class_key,
                        student_id=conflict.student_id,
                        course_code=conflict.course_code,
                        severity="warning",
                        issue_code=f"unresolved_{conflict.kind}",
                        message_vi=conflict.message_vi,
                    )
                    anomalies_logged += 1
                continue

            if action == "accept_new":
                deactivate_exam_record(conn, conflict.existing_record_id)
                records_deactivated += 1

            sheet = plan.files_to_import[conflict.incoming_sheet_index]
            batch_id = batch_ids[conflict.incoming_sheet_index]
            row = conflict.incoming_row
            upsert_student(
                conn,
                row.student_id,
                row.full_name,
                group_no=row.group_no,
                class_label=row.class_label,
                cohort=row.cohort,
                source_priority=10,
            )
            insert_exam_record(
                conn,
                batch_id=batch_id,
                class_key=plan.class_key,
                student_id=row.student_id,
                course_code=sheet.course_code,
                attempt_no=sheet.attempt_no,
                exam_date=sheet.exam_date,
                score_ck=float(row.score_ck) if row.score_ck is not None else None,
                score_th=float(row.score_th) if row.score_th is not None else None,
                score_hp=float(row.score_hp) if row.score_hp is not None else None,
                score_raw_text=row.score_raw_text,
                letter_grade=row.letter_grade,
                status=row.status,
                note=row.note,
                is_active=1,
            )
            records_inserted += 1

        for anomaly in plan.anomalies:
            batch_id = batch_ids.get(anomaly.sheet_index) if anomaly.sheet_index is not None else None
            insert_anomaly(
                conn,
                batch_id=batch_id,
                class_key=plan.class_key,
                student_id=anomaly.student_id,
                course_code=anomaly.course_code,
                severity=anomaly.severity,
                issue_code=anomaly.issue_code,
                message_vi=anomaly.message_vi,
            )
            anomalies_logged += 1

    return ImportSummary(
        files_imported=len(plan.files_to_import),
        files_skipped=plan.files_skipped,
        records_inserted=records_inserted,
        records_deactivated=records_deactivated,
        anomalies_logged=anomalies_logged,
    )
