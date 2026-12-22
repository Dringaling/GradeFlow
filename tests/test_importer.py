"""Failed-first tests for the decoupled 3-stage import pipeline (no TTY required)."""

from pathlib import Path
from unittest.mock import patch

import pytest

from gradeflow.db import connect_database, get_active_exam_records, initialize_schema, list_all_anomalies
from gradeflow.errors import UserCancelledError
from gradeflow.importer import (
    ConflictItem,
    apply_import_plan,
    detect_conflicts,
    resolve_conflicts,
)
from gradeflow.parsers.score_sheet import parse_score_sheet
from tests.fixtures.score_sheet_factory import create_numeric_score_sheet


def _setup_db(tmp_path: Path):
    conn = connect_database(tmp_path / "grades.db")
    initialize_schema(conn)
    return conn


def test_idempotent_sha256_skips_duplicate_file(tmp_path: Path) -> None:
    """Re-importing the exact same score sheet file skips it completely."""
    conn = _setup_db(tmp_path)
    try:
        sheet_path = create_numeric_score_sheet(tmp_path / "t81.xlsx")
        parsed = parse_score_sheet(sheet_path)

        plan1 = detect_conflicts(conn, "XNTHK3", [parsed])
        resolved1 = resolve_conflicts(plan1, lambda _: {})
        assert resolved1 is not None
        summary1 = apply_import_plan(conn, resolved1)
        assert summary1.files_imported == 1
        assert summary1.records_inserted == 1

        plan2 = detect_conflicts(conn, "XNTHK3", [parsed])
        assert plan2.files_skipped == 1
        assert plan2.files_to_import == []
        assert plan2.conflicts == []
    finally:
        conn.close()


def test_multi_section_courses_merge_without_conflicts(tmp_path: Path) -> None:
    """Two sections of the same course with disjoint students import cleanly."""
    conn = _setup_db(tmp_path)
    try:
        s1 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "t81.xlsx",
                object_code="GENB03.2627.XNTHK3.TH.T81T82",
                rows=[(1, "SV001", "Nguyễn Văn An", "7.0", "B", "")],
            )
        )
        s2 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "t83.xlsx",
                object_code="GENB03.2627.XNTHK3.TH.T83T84",
                rows=[(1, "SV002", "Trần Thị Bình", "8.0", "A", "")],
            )
        )

        plan = detect_conflicts(conn, "XNTHK3", [s1, s2])
        assert len(plan.conflicts) == 0
        resolved = resolve_conflicts(plan, lambda _: {})
        assert resolved is not None
        summary = apply_import_plan(conn, resolved)
        assert summary.files_imported == 2
        assert summary.records_inserted == 2
        assert len(get_active_exam_records(conn, "XNTHK3")) == 2
    finally:
        conn.close()


def test_identical_duplicate_student_logs_info_anomaly_without_duplicating_record(tmp_path: Path) -> None:
    """Same student/course/attempt with identical score and date logs info anomaly only."""
    conn = _setup_db(tmp_path)
    try:
        s1 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "t81.xlsx",
                object_code="GENB03.2627.XNTHK3.TH.T81T82",
                rows=[(1, "SV001", "Nguyễn Văn An", "7.0", "B", "")],
            )
        )
        apply_import_plan(conn, resolve_conflicts(detect_conflicts(conn, "XNTHK3", [s1]), lambda _: {}))

        s2 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "t83.xlsx",
                object_code="GENB03.2627.XNTHK3.TH.T83T84",
                rows=[(1, "SV001", "Nguyễn Văn An", "7.0", "B", "")],
            )
        )
        plan2 = detect_conflicts(conn, "XNTHK3", [s2])
        assert len(plan2.conflicts) == 0
        summary2 = apply_import_plan(conn, resolve_conflicts(plan2, lambda _: {}))
        assert summary2.records_inserted == 0
        assert len(get_active_exam_records(conn, "XNTHK3")) == 1
        anomalies = list_all_anomalies(conn, "XNTHK3")
        assert any(a["severity"] == "info" and a["issue_code"] == "duplicate_identical" for a in anomalies)
    finally:
        conn.close()


def test_regrade_conflict_accept_new_deactivates_old_record(tmp_path: Path) -> None:
    """Same exam session with changed score triggers regrade_or_reexport conflict."""
    conn = _setup_db(tmp_path)
    try:
        s1 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "first.xlsx",
                exam_date="24/10/2026",
                rows=[(1, "SV001", "Nguyễn Văn An", "5.0", "D", "")],
            )
        )
        apply_import_plan(conn, resolve_conflicts(detect_conflicts(conn, "XNTHK3", [s1]), lambda _: {}))

        s2 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "regrade.xlsx",
                exam_date="24/10/2026",
                exported_at="29/10/2026 10:00",
                rows=[(1, "SV001", "Nguyễn Văn An", "6.5", "C", "")],
            )
        )
        plan2 = detect_conflicts(conn, "XNTHK3", [s2])
        assert len(plan2.conflicts) == 1
        assert plan2.conflicts[0].kind == "regrade_or_reexport"

        resolved2 = resolve_conflicts(
            plan2,
            lambda items: {item.conflict_id: "accept_new" for item in items},
        )
        assert resolved2 is not None
        summary2 = apply_import_plan(conn, resolved2)
        assert summary2.records_deactivated == 1
        assert summary2.records_inserted == 1

        active = get_active_exam_records(conn, "XNTHK3")
        assert len(active) == 1
        assert active[0]["score_hp"] == 6.5
    finally:
        conn.close()


def test_different_exam_session_keep_as_next_attempt(tmp_path: Path) -> None:
    """Different exam_date with same attempt_no keeps both active when resolved as next attempt."""
    conn = _setup_db(tmp_path)
    try:
        s1 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "old.xlsx",
                object_code="GENB03.2526.XNTHK3",
                exam_date="24/10/2025",
                attempt_no=1,
                rows=[(1, "SV001", "Nguyễn Văn An", "3.0", "F", "")],
            )
        )
        apply_import_plan(conn, resolve_conflicts(detect_conflicts(conn, "XNTHK3", [s1]), lambda _: {}))

        s2 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "retake.xlsx",
                object_code="GENB03.2627.XNTHK3",
                exam_date="24/10/2026",
                attempt_no=1,
                rows=[(1, "SV001", "Nguyễn Văn An", "7.0", "B", "")],
            )
        )
        plan2 = detect_conflicts(conn, "XNTHK3", [s2])
        assert len(plan2.conflicts) == 1
        assert plan2.conflicts[0].kind == "different_exam_session"

        resolved2 = resolve_conflicts(
            plan2,
            lambda items: {item.conflict_id: "keep_as_next_attempt" for item in items},
        )
        summary2 = apply_import_plan(conn, resolved2)
        assert summary2.records_deactivated == 0
        assert len(get_active_exam_records(conn, "XNTHK3")) == 2
    finally:
        conn.close()


def test_resolve_conflicts_batch_and_cancel_writes_nothing(tmp_path: Path) -> None:
    """Cancelling conflict resolution (Esc/Ctrl-C) leaves the database untouched."""
    conn = _setup_db(tmp_path)
    try:
        s1 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "first.xlsx",
                rows=[
                    (1, "SV001", "An", "5.0", "D", ""),
                    (2, "SV002", "Bình", "5.0", "D", ""),
                    (3, "SV003", "Châu", "5.0", "D", ""),
                ],
            )
        )
        apply_import_plan(conn, resolve_conflicts(detect_conflicts(conn, "XNTHK3", [s1]), lambda _: {}))

        s2 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "second.xlsx",
                rows=[
                    (1, "SV001", "An", "6.0", "C", ""),
                    (2, "SV002", "Bình", "6.5", "C", ""),
                    (3, "SV003", "Châu", "7.0", "B", ""),
                ],
            )
        )
        plan2 = detect_conflicts(conn, "XNTHK3", [s2])
        assert len(plan2.conflicts) == 3

        def cancel_resolver(_items: list[ConflictItem]) -> dict[str, str]:
            raise UserCancelledError()

        assert resolve_conflicts(plan2, cancel_resolver) is None
        assert len(get_active_exam_records(conn, "XNTHK3")) == 3
        assert conn.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0] == 1
    finally:
        conn.close()


def test_apply_import_plan_rolls_back_atomically_on_failure(tmp_path: Path) -> None:
    """A failure during apply_import_plan rolls back all batches and records."""
    conn = _setup_db(tmp_path)
    try:
        s1 = parse_score_sheet(
            create_numeric_score_sheet(
                tmp_path / "first.xlsx",
                rows=[(1, "SV001", "An", "7.0", "B", "")],
            )
        )
        resolved = resolve_conflicts(detect_conflicts(conn, "XNTHK3", [s1]), lambda _: {})
        assert resolved is not None

        with patch("gradeflow.importer.insert_exam_record", side_effect=RuntimeError("db fail")):
            with pytest.raises(RuntimeError, match="db fail"):
                apply_import_plan(conn, resolved)

        assert conn.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM exam_records").fetchone()[0] == 0
    finally:
        conn.close()
