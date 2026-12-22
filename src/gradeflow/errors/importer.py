"""Import pipeline errors."""

from gradeflow.errors.base import GradeFlowError


class ImportError_(GradeFlowError):
    """Raised when the import pipeline fails validation or plan application."""
