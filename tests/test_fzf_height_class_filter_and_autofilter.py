"""Failed-first tests for Module 021: fzf fixed preview height, hidden/empty class filtering, and dynamic Excel AutoFilter."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

from openpyxl import load_workbook

from gradeflow.calculator import CalculatedCourseCell, CalculatedStudentRow, ClassReport
from gradeflow.cli import _list_available_classes
from gradeflow.config import ClassConfig, OutputConfig
from gradeflow.exporter import export_class_report
from gradeflow.tui_fzf import fzf_select_one
from tests.sandbox_helpers import discover_real_input_classes

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_fzf_preview_uses_fixed_85_percent_height_without_tilde(tmp_path: Path) -> None:
    """Preview-enabled fzf uses fixed --height from rules.toml (no ~) so preview pane does not shrink."""
    from gradeflow.tui_fzf import resolve_fzf_height

    fake_res = MagicMock(returncode=0, stdout="opt\tLabel\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        expected_height = resolve_fzf_height(tmp_path)
        fzf_select_one(["opt\tLabel"], header="Menu", preview_cmd="echo ok", root_dir=tmp_path)
        cmd_preview = mock_run.call_args[0][0]
        assert f"--height={expected_height}" in cmd_preview
        assert f"--height=~{expected_height}" not in cmd_preview
        assert "--min-height=22" in cmd_preview

        # Custom rules.toml override is respected dynamically.
        (tmp_path / "config").mkdir(exist_ok=True)
        (tmp_path / "config" / "rules.toml").write_text('[tui]\nfzf_height = "65%"\n', encoding="utf-8")
        fzf_select_one(["opt\tLabel"], header="Menu", preview_cmd="echo ok", root_dir=tmp_path)
        cmd_custom = mock_run.call_args[0][0]
        assert "--height=65%" in cmd_custom

        fzf_select_one(["opt\tLabel"], header="Chọn lớp", root_dir=tmp_path)
        cmd_plain = mock_run.call_args[0][0]
        assert "--height=~14" in cmd_plain


def test_list_available_classes_excludes_hidden_empty_temp_and_roster_only_dirs(tmp_path: Path) -> None:
    """Only non-hidden, non-example dirs containing at least one valid score sheet .xlsx are listed."""
    input_dir = tmp_path / "input"
    for name in (".stfolder", ".git", "class_example", "EMPTY", "TEMP_ONLY", "ROSTER_ONLY", "PHCNK3", "XNTHK3"):
        (input_dir / name).mkdir(parents=True)

    # Hidden and starter folders even with .xlsx inside must be excluded.
    (input_dir / ".stfolder" / "BangDiem_A.xlsx").write_bytes(b"hidden-xlsx")
    (input_dir / ".git" / "config").write_text("git", encoding="utf-8")
    (input_dir / "class_example" / "BangDiem_Ex.xlsx").write_bytes(b"ex")

    # Empty, temp-lock-only, and roster-only folders must be excluded.
    (input_dir / "EMPTY" / "HUONG_DAN.txt").write_text("guide", encoding="utf-8")
    (input_dir / "TEMP_ONLY" / "~$BangDiem.xlsx").write_bytes(b"lock")
    (input_dir / "ROSTER_ONLY" / "roster.xlsx").write_bytes(b"roster")

    # Valid class folders with real .xlsx score sheets.
    (input_dir / "PHCNK3" / "BangDiemLopHP_LANG01.xlsx").write_bytes(b"xlsx")
    (input_dir / "XNTHK3" / "BangDiemLopHP_GENB03.xlsx").write_bytes(b"xlsx")
    (input_dir / "XNTHK3" / "roster.xlsx").write_bytes(b"roster")

    assert _list_available_classes(tmp_path, "input") == ["PHCNK3", "XNTHK3"]
    assert discover_real_input_classes(input_dir) == ["PHCNK3", "XNTHK3"]


def _build_wide_report(student_count: int = 3, include_anomalies: bool = True) -> ClassReport:
    hk1 = [f"H{i}" for i in range(1, 9)]   # 8 courses -> 16 cols
    hk2 = [f"K{i}" for i in range(1, 7)]   # 6 courses -> 12 cols
    no_gpa = ["PF1"]                       # 1 course  -> 2 cols
    all_codes = [*hk1, *hk2, *no_gpa]      # 15 courses -> 30 cols (G..AJ), summary = AK(37), AL(38), AM(39)

    students = [
        CalculatedStudentRow(
            student_id=f"SV0{idx}",
            full_name=f"Sinh Viên {idx}",
            group_no="01",
            class_label="XNTHK3",
            dob="2008-01-01",
            course_cells={
                c: CalculatedCourseCell(c, "", Decimal("7.5") if c not in no_gpa else "Đ")
                for c in all_codes
            },
            hk1_gpa=Decimal("7.5"),
            hk2_gpa=Decimal("7.5"),
            year_gpa=Decimal("7.5"),
        )
        for idx in range(1, student_count + 1)
    ]
    anomalies = (
        [
            {
                "severity": "warning",
                "issue_code": "w1",
                "student_id": "SV01",
                "course_code": "H1",
                "message_vi": "Cảnh báo 1",
                "resolved": 0,
            },
            {
                "severity": "info",
                "issue_code": "w2",
                "student_id": "SV02",
                "course_code": "H2",
                "message_vi": "Cảnh báo 2",
                "resolved": 1,
            },
        ]
        if include_anomalies
        else []
    )
    return ClassReport(
        class_config=ClassConfig(class_key="XNTHK3", hk1=hk1, hk2=[*hk2, *no_gpa]),
        course_labels={c: c for c in all_codes},
        course_credits={c: (None if c in no_gpa else Decimal("2")) for c in all_codes},
        hk1_credits=Decimal("16"),
        hk2_credits=Decimal("12"),
        year_credits=Decimal("28"),
        students=students,
        anomalies=anomalies,
        graded_courses=set(all_codes),
        course_types={c: ("pass_fail" if c in no_gpa else "numeric") for c in all_codes},
    )


def test_exporter_sets_dynamic_autofilter_spanning_all_courses_summary_cols_and_students(
    tmp_path: Path,
) -> None:
    """Exported main sheet sets AutoFilter A5:AM8 (Row 5 filter header, Rows 6..8 students) and Kiem_tra A1:G3."""
    template = REPO_ROOT / "templates" / "output_template.xlsx"
    out_cfg = OutputConfig(
        value_mode="values",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=True,
        sort_students_by=["group_no", "full_name", "student_id"],
    )
    report = _build_wide_report(student_count=3, include_anomalies=True)

    for mode in ("values", "formula"):
        out_path = export_class_report(
            report, template, tmp_path / mode, out_cfg, mode_override=mode, date_str="20261228"
        )
        wb = load_workbook(out_path, data_only=False)
        try:
            ws = wb.active
            assert ws.max_column == 39  # AM = Cả năm
            assert ws.auto_filter.ref == "A5:AM8", f"mode={mode}: got {ws.auto_filter.ref!r}"
            assert ws.freeze_panes == "G6"

            audit_ws = wb["Kiem_tra"]
            assert audit_ws.auto_filter.ref == "A1:G3"
        finally:
            wb.close()


def test_exporter_autofilter_when_zero_students(tmp_path: Path) -> None:
    """With 0 students, AutoFilter stays cleanly on Row 5 (A5:AM5) without inverted bounds."""
    template = REPO_ROOT / "templates" / "output_template.xlsx"
    out_cfg = OutputConfig(
        value_mode="values",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=True,
        sort_students_by=["group_no", "full_name", "student_id"],
    )
    report = _build_wide_report(student_count=0, include_anomalies=False)
    out_path = export_class_report(report, template, tmp_path / "out", out_cfg, date_str="20261228")

    wb = load_workbook(out_path, data_only=False)
    try:
        assert wb.active.auto_filter.ref == "A5:AM5"
        assert wb["Kiem_tra"].auto_filter.ref == "A1:G1"
    finally:
        wb.close()
