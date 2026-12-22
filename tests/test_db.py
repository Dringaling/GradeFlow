"""Failed-first tests for the per-class SQLite database layer."""

from pathlib import Path
import sqlite3

import pytest

from gradeflow.db import (
    connect_database,
    deactivate_exam_record,
    get_active_exam_records,
    has_imported_sha256,
    initialize_schema,
    insert_anomaly,
    insert_exam_record,
    insert_import_batch,
    list_manual_overrides,
    list_unresolved_anomalies,
    resolve_anomaly,
    transaction,
    upsert_course,
    upsert_manual_override,
    upsert_student,
)


def test_initialize_schema_is_idempotent(tmp_path: Path) -> None:
    """Running initialize_schema twice creates all 6 tables, 3 indexes, and user_version 1."""
    db_path = tmp_path / "XNTHK3" / "grades.db"
    conn = connect_database(db_path)
    try:
        initialize_schema(conn)
        initialize_schema(conn)

        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {
            "import_batches",
            "students",
            "courses",
            "exam_records",
            "manual_overrides",
            "anomalies",
        }.issubset(tables)

        indexes = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        assert {
            "idx_exam_records_lookup",
            "idx_exam_records_class_course",
            "idx_anomalies_unresolved",
        }.issubset(indexes)

        version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == 1
    finally:
        conn.close()


def test_foreign_key_and_check_constraints_enforced(tmp_path: Path) -> None:
    """SQLite rejects invalid foreign keys, attempt_no < 1, and unknown status values."""
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        batch_id = insert_import_batch(
            conn,
            class_key="XNTHK3",
            file_role="score_sheet",
            file_name="a.xlsx",
            file_sha256="sha1",
            object_code="GENB03.2627.XNTHK3",
            course_code="GENB03",
            academic_year="2627",
            class_code="XNTHK3",
            extra_tags=None,
            exam_date="2026-10-24",
            attempt_no=1,
        )
        upsert_course(conn, "GENB03", "SINH HỌC", "Sinh học", 3.0, "numeric", True)

        with pytest.raises(sqlite3.IntegrityError):
            insert_exam_record(
                conn,
                batch_id=batch_id,
                class_key="XNTHK3",
                student_id="MISSING_SV",
                course_code="GENB03",
                attempt_no=1,
                exam_date="2026-10-24",
                score_hp=8.0,
                status="passed",
            )

        upsert_student(conn, "SV001", "Nguyễn Văn A", source_priority=10)
        with pytest.raises(sqlite3.IntegrityError):
            insert_exam_record(
                conn,
                batch_id=batch_id,
                class_key="XNTHK3",
                student_id="SV001",
                course_code="GENB03",
                attempt_no=0,
                exam_date="2026-10-24",
                score_hp=8.0,
                status="passed",
            )

        with pytest.raises(sqlite3.IntegrityError):
            insert_exam_record(
                conn,
                batch_id=batch_id,
                class_key="XNTHK3",
                student_id="SV001",
                course_code="GENB03",
                attempt_no=1,
                exam_date="2026-10-24",
                score_hp=8.0,
                status="bogus_status",
            )
    finally:
        conn.close()


def test_sha256_dedup_and_multi_section_batches(tmp_path: Path) -> None:
    """Duplicate SHA-256 is rejected, while different sections of the same course succeed."""
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        assert not has_imported_sha256(conn, "XNTHK3", "score_sheet", "hash-a")

        insert_import_batch(
            conn,
            class_key="XNTHK3",
            file_role="score_sheet",
            file_name="t81.xlsx",
            file_sha256="hash-a",
            object_code="GENB03.2627.XNTHK3.TH.T81T82",
            course_code="GENB03",
            academic_year="2627",
            class_code="XNTHK3",
            extra_tags="TH.T81T82",
            exam_date="2026-10-24",
            attempt_no=1,
        )
        assert has_imported_sha256(conn, "XNTHK3", "score_sheet", "hash-a")

        with pytest.raises(sqlite3.IntegrityError):
            insert_import_batch(
                conn,
                class_key="XNTHK3",
                file_role="score_sheet",
                file_name="t81-copy.xlsx",
                file_sha256="hash-a",
                object_code="GENB03.2627.XNTHK3.TH.T81T82",
                course_code="GENB03",
                academic_year="2627",
                class_code="XNTHK3",
                extra_tags="TH.T81T82",
                exam_date="2026-10-24",
                attempt_no=1,
            )

        second_batch_id = insert_import_batch(
            conn,
            class_key="XNTHK3",
            file_role="score_sheet",
            file_name="t83.xlsx",
            file_sha256="hash-b",
            object_code="GENB03.2627.XNTHK3.TH.T83T84",
            course_code="GENB03",
            academic_year="2627",
            class_code="XNTHK3",
            extra_tags="TH.T83T84",
            exam_date="2026-10-24",
            attempt_no=1,
        )
        assert second_batch_id > 0
    finally:
        conn.close()


def test_student_source_priority_preserves_roster_fields(tmp_path: Path) -> None:
    """Lower-priority score_sheet does not overwrite dob or group_no from roster."""
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        upsert_student(
            conn,
            "SV001",
            "Trần Thị B",
            dob="2008-05-12",
            group_no="02",
            class_label="XNTHK3",
            cohort="2026-2030",
            source_priority=30,
        )
        upsert_student(
            conn,
            "SV001",
            "Trần Thị B",
            dob=None,
            group_no="99",
            class_label="OTHER",
            source_priority=10,
        )
        row = conn.execute("SELECT * FROM students WHERE student_id = 'SV001'").fetchone()
        assert row["dob"] == "2008-05-12"
        assert row["group_no"] == "02"
        assert row["source_priority"] == 30
    finally:
        conn.close()


def test_transaction_rolls_back_on_error(tmp_path: Path) -> None:
    """Exceptions raised inside transaction() roll back all pending writes."""
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        with pytest.raises(RuntimeError):
            with transaction(conn):
                upsert_student(conn, "SV002", "Lê Văn C", source_priority=10)
                raise RuntimeError("boom")
        count = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
        assert count == 0
    finally:
        conn.close()


def test_manual_overrides_and_anomalies_and_deactivation(tmp_path: Path) -> None:
    """Deactivation, overrides, and unresolved anomaly filtering work cleanly."""
    conn = connect_database(tmp_path / "grades.db")
    try:
        initialize_schema(conn)
        batch_id = insert_import_batch(
            conn,
            class_key="XNTHK3",
            file_role="score_sheet",
            file_name="a.xlsx",
            file_sha256="hash-1",
            object_code="GENB03.2627.XNTHK3",
            course_code="GENB03",
            academic_year="2627",
            class_code="XNTHK3",
            extra_tags=None,
            exam_date="2026-10-24",
            attempt_no=1,
        )
        upsert_student(conn, "SV001", "Nguyễn Văn A", source_priority=10)
        upsert_course(conn, "GENB03", "SINH HỌC", "Sinh học", 3.0, "numeric", True)

        record_id = insert_exam_record(
            conn,
            batch_id=batch_id,
            class_key="XNTHK3",
            student_id="SV001",
            course_code="GENB03",
            attempt_no=1,
            exam_date="2026-10-24",
            score_hp=5.5,
            status="passed",
        )
        assert len(get_active_exam_records(conn, "XNTHK3")) == 1
        deactivate_exam_record(conn, record_id)
        assert len(get_active_exam_records(conn, "XNTHK3")) == 0

        upsert_manual_override(
            conn,
            class_key="XNTHK3",
            student_id="SV001",
            course_code="GENB03",
            attempt_no=1,
            override_score=None,
            override_status="special_k",
            reason="Nhập tay K",
        )
        overrides = list_manual_overrides(conn, "XNTHK3")
        assert len(overrides) == 1
        assert overrides[0]["override_status"] == "special_k"

        anomaly_id = insert_anomaly(
            conn,
            batch_id=batch_id,
            class_key="XNTHK3",
            student_id="SV001",
            course_code="GENB03",
            severity="warning",
            issue_code="formula_mismatch",
            message_vi="Lệch điểm học phần",
        )
        assert len(list_unresolved_anomalies(conn, "XNTHK3")) == 1
        resolve_anomaly(conn, anomaly_id)
        assert len(list_unresolved_anomalies(conn, "XNTHK3")) == 0
    finally:
        conn.close()
