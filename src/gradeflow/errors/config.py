"""Configuration loading and validation errors."""

from gradeflow.errors.base import GradeFlowError


class ConfigError(GradeFlowError):
    """Raised when a TOML config file is missing, malformed, or invalid."""
