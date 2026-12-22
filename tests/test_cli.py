"""Failed-first tests for VietnameseArgumentParser and CLI subcommands."""

from pathlib import Path
from unittest.mock import patch

import pytest

from gradeflow.cli import build_parser, main


def test_missing_class_key_reports_vietnamese_error(capsys: pytest.CaptureFixture[str]) -> None:
    """Omitting class_key on 'import' prints Vietnamese error instead of English argparse text."""
    parser = build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["import"])
    assert exc_info.value.code == 2
    stderr = capsys.readouterr().err
    assert "Lỗi tham số CLI" in stderr
    assert "the following arguments are required" not in stderr.lower()


def test_invalid_export_mode_reports_vietnamese_error(capsys: pytest.CaptureFixture[str]) -> None:
    """Invalid --mode value prints Vietnamese choice error."""
    parser = build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["export", "XNTHK3", "--mode", "pdf"])
    assert exc_info.value.code == 2
    stderr = capsys.readouterr().err
    assert "Lỗi tham số CLI" in stderr
    assert "values" in stderr and "formula" in stderr


def test_export_subcommand_passes_mode_formula(tmp_path: Path) -> None:
    """'gradeflow export XNTHK3 --mode formula' dispatches to handle_export with formula mode."""
    with patch("gradeflow.cli.handle_export", return_value=tmp_path / "out.xlsx") as mock_export:
        code = main(["export", "XNTHK3", "--mode", "formula"])
    assert code == 0
    mock_export.assert_called_once()
    call_kwargs = mock_export.call_args.kwargs
    assert call_kwargs["class_key"] == "XNTHK3"
    assert call_kwargs["mode_override"] == "formula"
