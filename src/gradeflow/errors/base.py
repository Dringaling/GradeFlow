"""Base domain exceptions for GradeFlow."""

from gradeflow.messages import common as common_messages


class GradeFlowError(Exception):
    """Base error carrying a localized Vietnamese message."""


class UserCancelledError(GradeFlowError):
    """Raised when the user cancels an interactive prompt (Esc/Ctrl-C)."""

    def __init__(self, message: str = common_messages.USER_CANCELLED) -> None:
        """Initialize cancellation error with a default Vietnamese message."""
        super().__init__(message)
