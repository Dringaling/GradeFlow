"""Per-class SQLite database layer following docs/design/00-db-schema.md (v1)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

SCHEMA_VERSION = 1

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS import_batches (
    batch_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    class_key      TEXT    NOT NULL,
    file_role      TEXT    NOT NULL CHECK (file_role IN ('score_sheet', 'output_example', 'roster')),
    file_name      TEXT    NOT NULL,
    file_sha256    TEXT    NOT NULL,
    object_code    TEXT,
    course_code    TEXT,
    academic_year  TEXT,
    class_code     TEXT,
    extra_tags     TEXT,
    exam_date      TEXT,
    attempt_no     INTEGER,
    system_calc_at TEXT,
    exported_at    TEXT,
    imported_at    TEXT    NOT NULL,
    UNIQUE (class_key, file_role, file_sha256)
);

CREATE TABLE IF NOT EXISTS students (
    student_id      TEXT    PRIMARY KEY,
    full_name       TEXT    NOT NULL,
    dob             TEXT,
    group_no        TEXT,
    class_label     TEXT,
    cohort          TEXT,
    source_priority INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS courses (
    course_code    TEXT    PRIMARY KEY,
    official_name  TEXT    NOT NULL,
    display_name   TEXT    NOT NULL,
    credits        REAL,
    score_type     TEXT    NOT NULL CHECK (score_type IN ('numeric', 'pass_fail')),
    is_gpa_counted INTEGER NOT NULL CHECK (is_gpa_counted IN (0, 1)),
    updated_at     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS exam_records (
    record_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id       INTEGER NOT NULL REFERENCES import_batches(batch_id) ON DELETE RESTRICT,
    class_key      TEXT    NOT NULL,
    student_id     TEXT    NOT NULL REFERENCES students(student_id) ON DELETE RESTRICT,
    course_code    TEXT    NOT NULL REFERENCES courses(course_code) ON DELETE RESTRICT,
    attempt_no     INTEGER NOT NULL CHECK (attempt_no >= 1),
    exam_date      TEXT,
    score_ck       REAL,
    score_th       REAL,
    score_hp       REAL,
    score_raw_text TEXT,
    letter_grade   TEXT,
    status         TEXT    NOT NULL CHECK (status IN (
        'passed', 'failed', 'pass_dk', 'fail_dk', 'special_k', 'absent', 'other'
    )),
    note           TEXT,
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS manual_overrides (
    override_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    class_key       TEXT    NOT NULL,
    student_id      TEXT    NOT NULL,
    course_code     TEXT    NOT NULL,
    attempt_no      INTEGER NOT NULL CHECK (attempt_no >= 1),
    override_score  REAL,
    override_status TEXT,
    reason          TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL,
    UNIQUE (class_key, student_id, course_code, attempt_no)
);

CREATE TABLE IF NOT EXISTS anomalies (
    anomaly_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id    INTEGER REFERENCES import_batches(batch_id) ON DELETE SET NULL,
    class_key   TEXT    NOT NULL,
    student_id  TEXT,
    course_code TEXT,
    severity    TEXT    NOT NULL CHECK (severity IN ('info', 'warning', 'error')),
    issue_code  TEXT    NOT NULL,
    message_vi  TEXT    NOT NULL,
    resolved    INTEGER NOT NULL DEFAULT 0 CHECK (resolved IN (0, 1)),
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_exam_records_lookup
    ON exam_records (student_id, course_code, attempt_no, is_active);

CREATE INDEX IF NOT EXISTS idx_exam_records_class_course
    ON exam_records (class_key, course_code, is_active);

CREATE INDEX IF NOT EXISTS idx_anomalies_unresolved
    ON anomalies (class_key, resolved, severity);
"""


def utc_now_iso() -> str:
    """Return the current UTC timestamp formatted as an ISO 8601 string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect_database(db_path: Path) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled and Row factory configured.

    Input:
        db_path: Path to data/{class_key}/grades.db (parent dirs created automatically).
    Output:
        Open sqlite3.Connection.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    # isolation_level=None keeps explicit transaction() blocks deterministic.
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def initialize_schema(conn: sqlite3.Connection) -> None:
    """Create all GradeFlow tables and indexes idempotently and set PRAGMA user_version.

    Input:
        conn: Open SQLite connection.
    Output:
        None. Commits DDL changes immediately.
    """
    conn.executescript(SCHEMA_DDL)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
    conn.commit()


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block of SQLite statements atomically, rolling back on any exception.

    Input:
        conn: Open SQLite connection.
    Output:
        Yields the same connection inside an active transaction.
    """
    try:
        conn.execute("BEGIN")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def has_imported_sha256(
    conn: sqlite3.Connection,
    class_key: str,
    file_role: str,
    file_sha256: str,
) -> bool:
    """Check whether a file with the given SHA-256 was already imported for this role.

    Input:
        conn: Open SQLite connection.
        class_key: Class directory key.
        file_role: One of 'score_sheet', 'output_example', 'roster'.
        file_sha256: Hex digest of the file bytes.
    Output:
        True if already recorded in import_batches, False otherwise.
    """
    row = conn.execute(
        """
        SELECT 1 FROM import_batches
        WHERE class_key = ? AND file_role = ? AND file_sha256 = ?
        LIMIT 1
        """,
        (class_key, file_role, file_sha256),
    ).fetchone()
    return row is not None


def insert_import_batch(
    conn: sqlite3.Connection,
    *,
    class_key: str,
    file_role: str,
    file_name: str,
    file_sha256: str,
    object_code: str | None = None,
    course_code: str | None = None,
    academic_year: str | None = None,
    class_code: str | None = None,
    extra_tags: str | None = None,
    exam_date: str | None = None,
    attempt_no: int | None = None,
    system_calc_at: str | None = None,
    exported_at: str | None = None,
    imported_at: str | None = None,
) -> int:
    """Insert a new import batch row and return its generated batch_id.

    Input:
        conn: Open SQLite connection.
        class_key..imported_at: Columns matching import_batches schema.
    Output:
        Integer batch_id primary key. Raises sqlite3.IntegrityError on duplicate SHA-256.
    """
    cursor = conn.execute(
        """
        INSERT INTO import_batches (
            class_key, file_role, file_name, file_sha256,
            object_code, course_code, academic_year, class_code, extra_tags,
            exam_date, attempt_no, system_calc_at, exported_at, imported_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            class_key,
            file_role,
            file_name,
            file_sha256,
            object_code,
            course_code,
            academic_year,
            class_code,
            extra_tags,
            exam_date,
            attempt_no,
            system_calc_at,
            exported_at,
            imported_at or utc_now_iso(),
        ),
    )
    return int(cursor.lastrowid)


def upsert_student(
    conn: sqlite3.Connection,
    student_id: str,
    full_name: str,
    *,
    dob: str | None = None,
    group_no: str | None = None,
    class_label: str | None = None,
    cohort: str | None = None,
    source_priority: int = 10,
) -> None:
    """Insert or update a student while protecting higher-priority metadata (e.g., roster).

    Input:
        conn: Open SQLite connection.
        student_id: Unique Mã SV.
        full_name: Student full name.
        dob..cohort: Optional demographic fields.
        source_priority: Higher wins (score_sheet=10, output_example=20, roster=30).
    Output:
        None.
    """
    conn.execute(
        """
        INSERT INTO students (
            student_id, full_name, dob, group_no, class_label, cohort, source_priority
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(student_id) DO UPDATE SET
            full_name = CASE
                WHEN excluded.source_priority >= students.source_priority THEN excluded.full_name
                ELSE students.full_name
            END,
            dob = CASE
                WHEN excluded.source_priority >= students.source_priority AND excluded.dob IS NOT NULL
                    THEN excluded.dob
                ELSE COALESCE(students.dob, excluded.dob)
            END,
            group_no = CASE
                WHEN excluded.source_priority >= students.source_priority AND excluded.group_no IS NOT NULL
                    THEN excluded.group_no
                ELSE COALESCE(students.group_no, excluded.group_no)
            END,
            class_label = CASE
                WHEN excluded.source_priority >= students.source_priority AND excluded.class_label IS NOT NULL
                    THEN excluded.class_label
                ELSE COALESCE(students.class_label, excluded.class_label)
            END,
            cohort = CASE
                WHEN excluded.source_priority >= students.source_priority AND excluded.cohort IS NOT NULL
                    THEN excluded.cohort
                ELSE COALESCE(students.cohort, excluded.cohort)
            END,
            source_priority = MAX(students.source_priority, excluded.source_priority)
        """,
        (student_id, full_name, dob, group_no, class_label, cohort, source_priority),
    )


def upsert_course(
    conn: sqlite3.Connection,
    course_code: str,
    official_name: str,
    display_name: str,
    credits: float | None,
    score_type: str,
    is_gpa_counted: bool,
    *,
    updated_at: str | None = None,
) -> None:
    """Insert or update a course catalog entry inside the class SQLite DB.

    Input:
        conn: Open SQLite connection.
        course_code..is_gpa_counted: Columns matching courses schema.
        updated_at: Optional ISO timestamp.
    Output:
        None.
    """
    conn.execute(
        """
        INSERT INTO courses (
            course_code, official_name, display_name, credits,
            score_type, is_gpa_counted, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(course_code) DO UPDATE SET
            official_name = excluded.official_name,
            display_name = excluded.display_name,
            credits = COALESCE(excluded.credits, courses.credits),
            score_type = excluded.score_type,
            is_gpa_counted = excluded.is_gpa_counted,
            updated_at = excluded.updated_at
        """,
        (
            course_code,
            official_name,
            display_name,
            credits,
            score_type,
            1 if is_gpa_counted else 0,
            updated_at or utc_now_iso(),
        ),
    )


def insert_exam_record(
    conn: sqlite3.Connection,
    *,
    batch_id: int,
    class_key: str,
    student_id: str,
    course_code: str,
    attempt_no: int,
    exam_date: str | None = None,
    score_ck: float | None = None,
    score_th: float | None = None,
    score_hp: float | None = None,
    score_raw_text: str | None = None,
    letter_grade: str | None = None,
    status: str = "other",
    note: str | None = None,
    is_active: int = 1,
) -> int:
    """Insert one exam attempt row and return its record_id.

    Input:
        conn: Open SQLite connection.
        batch_id..is_active: Columns matching exam_records schema.
    Output:
        Integer record_id primary key.
    """
    cursor = conn.execute(
        """
        INSERT INTO exam_records (
            batch_id, class_key, student_id, course_code, attempt_no,
            exam_date, score_ck, score_th, score_hp, score_raw_text,
            letter_grade, status, note, is_active
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            batch_id,
            class_key,
            student_id,
            course_code,
            attempt_no,
            exam_date,
            score_ck,
            score_th,
            score_hp,
            score_raw_text,
            letter_grade,
            status,
            note,
            is_active,
        ),
    )
    return int(cursor.lastrowid)


def deactivate_exam_record(conn: sqlite3.Connection, record_id: int) -> None:
    """Mark an existing exam record inactive after a confirmed regrade replacement.

    Input:
        conn: Open SQLite connection.
        record_id: Primary key in exam_records.
    Output:
        None.
    """
    conn.execute("UPDATE exam_records SET is_active = 0 WHERE record_id = ?", (record_id,))


def get_active_exam_records(
    conn: sqlite3.Connection,
    class_key: str,
    *,
    course_code: str | None = None,
) -> list[sqlite3.Row]:
    """Fetch active exam records joined with batch metadata for a class.

    Input:
        conn: Open SQLite connection.
        class_key: Class directory key.
        course_code: Optional filter for one course.
    Output:
        List of sqlite3.Row records with is_active = 1.
    """
    if course_code is not None:
        return conn.execute(
            """
            SELECT r.*, b.file_name, b.object_code, b.academic_year, b.system_calc_at, b.exported_at
            FROM exam_records r
            JOIN import_batches b ON b.batch_id = r.batch_id
            WHERE r.class_key = ? AND r.course_code = ? AND r.is_active = 1
            ORDER BY r.student_id, r.course_code, r.exam_date, r.attempt_no
            """,
            (class_key, course_code),
        ).fetchall()
    return conn.execute(
        """
        SELECT r.*, b.file_name, b.object_code, b.academic_year, b.system_calc_at, b.exported_at
        FROM exam_records r
        JOIN import_batches b ON b.batch_id = r.batch_id
        WHERE r.class_key = ? AND r.is_active = 1
        ORDER BY r.student_id, r.course_code, r.exam_date, r.attempt_no
        """,
        (class_key,),
    ).fetchall()


def list_students(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return all student rows stored in the class database."""
    return conn.execute("SELECT * FROM students").fetchall()


def list_courses(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """Return a mapping of course_code to sqlite3.Row from the courses table."""
    rows = conn.execute("SELECT * FROM courses").fetchall()
    return {str(row["course_code"]): row for row in rows}


def upsert_manual_override(
    conn: sqlite3.Connection,
    *,
    class_key: str,
    student_id: str,
    course_code: str,
    attempt_no: int,
    override_score: float | None,
    override_status: str | None,
    reason: str,
    updated_at: str | None = None,
) -> None:
    """Insert or update a manual score/status override without altering exam_records.

    Input:
        conn: Open SQLite connection.
        class_key..updated_at: Columns matching manual_overrides schema.
    Output:
        None.
    """
    conn.execute(
        """
        INSERT INTO manual_overrides (
            class_key, student_id, course_code, attempt_no,
            override_score, override_status, reason, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(class_key, student_id, course_code, attempt_no) DO UPDATE SET
            override_score = excluded.override_score,
            override_status = excluded.override_status,
            reason = excluded.reason,
            updated_at = excluded.updated_at
        """,
        (
            class_key,
            student_id,
            course_code,
            attempt_no,
            override_score,
            override_status,
            reason,
            updated_at or utc_now_iso(),
        ),
    )


def list_manual_overrides(conn: sqlite3.Connection, class_key: str) -> list[sqlite3.Row]:
    """Return all manual overrides for a given class."""
    return conn.execute(
        "SELECT * FROM manual_overrides WHERE class_key = ? ORDER BY student_id, course_code, attempt_no",
        (class_key,),
    ).fetchall()


def insert_anomaly(
    conn: sqlite3.Connection,
    *,
    batch_id: int | None,
    class_key: str,
    student_id: str | None,
    course_code: str | None,
    severity: str,
    issue_code: str,
    message_vi: str,
    created_at: str | None = None,
) -> int:
    """Insert an audit warning/info/error entry into anomalies.

    Input:
        conn: Open SQLite connection.
        batch_id..created_at: Columns matching anomalies schema.
    Output:
        Integer anomaly_id primary key.
    """
    cursor = conn.execute(
        """
        INSERT INTO anomalies (
            batch_id, class_key, student_id, course_code,
            severity, issue_code, message_vi, resolved, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            batch_id,
            class_key,
            student_id,
            course_code,
            severity,
            issue_code,
            message_vi,
            created_at or utc_now_iso(),
        ),
    )
    return int(cursor.lastrowid)


def list_unresolved_anomalies(conn: sqlite3.Connection, class_key: str) -> list[sqlite3.Row]:
    """Return unresolved anomalies for a class ordered by severity then creation time."""
    return conn.execute(
        """
        SELECT * FROM anomalies
        WHERE class_key = ? AND resolved = 0
        ORDER BY
            CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END,
            created_at,
            anomaly_id
        """,
        (class_key,),
    ).fetchall()


def list_all_anomalies(conn: sqlite3.Connection, class_key: str) -> list[sqlite3.Row]:
    """Return all anomalies (resolved and unresolved) for audit sheet export."""
    return conn.execute(
        "SELECT * FROM anomalies WHERE class_key = ? ORDER BY anomaly_id",
        (class_key,),
    ).fetchall()


def resolve_anomaly(conn: sqlite3.Connection, anomaly_id: int) -> None:
    """Mark an anomaly record as resolved.

    Input:
        conn: Open SQLite connection.
        anomaly_id: Primary key in anomalies.
    Output:
        None.
    """
    conn.execute("UPDATE anomalies SET resolved = 1 WHERE anomaly_id = ?", (anomaly_id,))


def list_imported_score_sheet_courses(conn: sqlite3.Connection, class_key: str) -> set[str]:
    """Return all course_codes that have at least one imported score_sheet batch for this class."""
    rows = conn.execute(
        """
        SELECT DISTINCT course_code FROM import_batches
        WHERE class_key = ? AND file_role = 'score_sheet' AND course_code IS NOT NULL
        """,
        (class_key,),
    ).fetchall()
    return {str(row["course_code"]) for row in rows if row["course_code"]}
