"""Export and calculation errors."""

from gradeflow.errors.base import GradeFlowError


class ExportError(GradeFlowError):
    """Raised when grade calculation or workbook export cannot proceed."""
