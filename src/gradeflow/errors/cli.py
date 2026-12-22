"""CLI and external binary dependency errors."""

from gradeflow.errors.base import GradeFlowError


class CliDependencyError(GradeFlowError):
    """Raised when required CLI binaries (fzf/gum) are unavailable."""
