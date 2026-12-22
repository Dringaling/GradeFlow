"""Input workbook and roster parser errors."""

from gradeflow.errors.base import GradeFlowError


class ParserError(GradeFlowError):
    """Raised when an input spreadsheet or CSV file cannot be parsed."""
