"""Database errors."""

from gradeflow.errors.base import GradeFlowError


class DatabaseError(GradeFlowError):
    """Raised when SQLite initialization or query execution fails."""
