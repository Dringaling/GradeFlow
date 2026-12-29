"""Clean-install release sandbox tests using real available input/ classes (auto-cleaned)."""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
import pytest

from gradeflow.cli import handle_check, handle_courses, handle_export, handle_extract_example, handle_import
from gradeflow.config import load_courses_catalog
from gradeflow.errors import ExportError
from gradeflow.parsers import is_temp_office_file
from tests.sandbox_helpers import clean_install_sandbox, discover_real_input_classes

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_discover_real_input_classes_ignores_class_example_and_empty_dirs(tmp_path: Path) -> None:
    """Only non-example directories containing at least one real .xlsx sheet are discovered."""
    input_dir = tmp_path / "input"
    (input_dir / "class_example").mkdir(parents=True)
    (input_dir / "class_example" / "HUONG_DAN.txt").write_text("guide", encoding="utf-8")
    (input_dir / "class_example" / "fake.xlsx").write_bytes(b"ignored")

    (input_dir / "EMPTY_CLS").mkdir()
    (input_dir / "EMPTY_CLS" / "HUONG_DAN.txt").write_text("no xlsx", encoding="utf-8")
    (input_dir / "EMPTY_CLS" / "~$lock.xlsx").write_bytes(b"temp lock")

    (input_dir / "CLS_B").mkdir()
    (input_dir / "CLS_B" / "sheet1.xlsx").write_bytes(b"xlsx")
    (input_dir / "CLS_A").mkdir()
    (input_dir / "CLS_A" / "sheet2.xlsx").write_bytes(b"xlsx")

    assert discover_real_input_classes(input_dir) == ["CLS_A", "CLS_B"]
    assert discover_real_input_classes(tmp_path / "missing_input") == []


def test_clean_install_sandbox_bootstraps_only_example_configs_and_cleans_up_on_error(
    tmp_path: Path,
) -> None:
    """Sandbox isolates from local dev state, skips temp lock files, and deletes itself even on failure."""
    fake_repo = tmp_path / "fake_repo"
    (fake_repo / "config" / "classes").mkdir(parents=True)
    (fake_repo / "templates").mkdir(parents=True)
    (fake_repo / "data" / "LOP1").mkdir(parents=True)
    (fake_repo / "output").mkdir(parents=True)
    (fake_repo / "input" / "LOP1" / "output_example").mkdir(parents=True)

    # Example files (shipped in clean release)
    (fake_repo / "config" / "rules.example.toml").write_text(
        '[paths]\ninput_dir = "input"\noutput_dir = "output"\ndb_path = "data/{class_key}/grades.db"\n',
        encoding="utf-8",
    )
    (fake_repo / "config" / "courses.example.toml").write_text("# clean catalog\n", encoding="utf-8")
    (fake_repo / "config" / "classes" / "example.toml").write_text('[meta]\nclass_key = "EXAMPLE"\n', encoding="utf-8")
    (fake_repo / "templates" / "output_template.xlsx").write_bytes(b"tpl")

    # Local dev state that MUST NOT leak into the clean-install sandbox
    (fake_repo / "config" / "courses.toml").write_text("[LEAKED]\nofficial_name = 'LEAK'\n", encoding="utf-8")
    (fake_repo / "config" / "classes" / "LOP1.toml").write_text('[meta]\nclass_key = "LOP1"\n', encoding="utf-8")
    (fake_repo / "data" / "LOP1" / "grades.db").write_bytes(b"stale-db")
    (fake_repo / "output" / "stale.xlsx").write_bytes(b"stale-out")

    # Real input + temp Office lock file
    (fake_repo / "input" / "LOP1" / "sheet.xlsx").write_bytes(b"real-sheet")
    (fake_repo / "input" / "LOP1" / "~$sheet.xlsx").write_bytes(b"temp-lock")
    (fake_repo / "input" / "LOP1" / "output_example" / "sample.xlsx").write_bytes(b"sample")

    created_sandbox_path: Path | None = None
    with pytest.raises(RuntimeError, match="boom"):
        with clean_install_sandbox(fake_repo, class_keys=["LOP1"]) as sb:
            created_sandbox_path = sb
            assert sb.is_dir()
            # Local dev configs/data/output must NOT leak
            assert not (sb / "config" / "classes" / "LOP1.toml").exists()
            assert not (sb / "data" / "LOP1" / "grades.db").exists()
            assert not (sb / "output" / "stale.xlsx").exists()
            assert "LEAKED" not in (sb / "config" / "courses.toml").read_text(encoding="utf-8")
            # Bootstrapped configs and copied input must exist, temp lock skipped
            assert (sb / "config" / "rules.toml").is_file()
            assert (sb / "config" / "courses.toml").is_file()
            assert (sb / "input" / "LOP1" / "sheet.xlsx").is_file()
            assert not (sb / "input" / "LOP1" / "~$sheet.xlsx").exists()
            assert (sb / "input" / "LOP1" / "output_example" / "sample.xlsx").is_file()
            raise RuntimeError("boom")

    assert created_sandbox_path is not None
    assert not created_sandbox_path.exists()


def test_real_input_sandbox_skips_when_no_real_classes_available(tmp_path: Path) -> None:
    """When input/ only has class_example (no real classes), discovery yields empty so sandbox skips."""
    input_dir = tmp_path / "input"
    (input_dir / "class_example").mkdir(parents=True)
    (input_dir / "class_example" / "HUONG_DAN.txt").write_text("guide", encoding="utf-8")

    with pytest.raises(pytest.skip.Exception):
        classes = discover_real_input_classes(input_dir)
        if not classes:
            pytest.skip("Không có thư mục lớp thật nào trong input/ — bỏ qua sandbox test.")


def test_clean_install_sandbox_runs_on_available_real_inputs(capsys: pytest.CaptureFixture[str]) -> None:
    """Copy available real input/ classes into a clean-install sandbox, run pipeline, and verify cleanup."""
    real_classes = discover_real_input_classes(REPO_ROOT / "input")
    if not real_classes:
        pytest.skip("Không có file input lớp thật nào trong GradeFlow/input/ — bỏ qua sandbox test.")

    for class_key in real_classes:
        sandbox_path: Path | None = None
        with clean_install_sandbox(REPO_ROOT, class_keys=[class_key]) as sb:
            sandbox_path = sb

            assert handle_import(class_key=class_key, root_dir=sb) == 0
            assert (sb / "data" / class_key / "grades.db").is_file()
            assert (sb / "config" / "classes" / f"{class_key}.toml").is_file()

            example_dir = sb / "input" / class_key / "output_example"
            has_example_xlsx = example_dir.is_dir() and any(
                p.is_file() and not is_temp_office_file(p) for p in example_dir.glob("*.xlsx")
            )
            example_skipped = False
            if has_example_xlsx:
                capsys.readouterr()
                assert handle_extract_example(class_key=class_key, root_dir=sb, auto_yes=True) == 0
                example_skipped = "BỎ QUA FILE BÁO CÁO MẪU" in capsys.readouterr().out

            assert handle_check(class_key=class_key, root_dir=sb, prompt_override=False) == 0

            catalog = load_courses_catalog(sb / "config" / "courses.toml")
            if has_example_xlsx and not example_skipped and "LANG01" in catalog:
                assert catalog["LANG01"].credits == 3.0
                assert catalog["LANG01"].output_alias == "Ngoại ngữ 1"
            if has_example_xlsx and not example_skipped and "PHYL00" in catalog:
                assert catalog["PHYL00"].credits == 3.0
                assert catalog["PHYL00"].output_alias == "Triết học"

            missing_credit_codes = [
                code
                for code, entry in catalog.items()
                if entry.score_type == "numeric" and (entry.credits is None or entry.credits <= 0)
            ]
            if missing_credit_codes:
                with pytest.raises(ExportError):
                    handle_export(class_key=class_key, mode_override="values", root_dir=sb)
                for code in missing_credit_codes:
                    assert handle_courses(
                        class_key=class_key,
                        course_code=code,
                        credits_raw="2",
                        root_dir=sb,
                    ) == 0

            out_values = handle_export(class_key=class_key, mode_override="values", root_dir=sb)
            out_formula = handle_export(class_key=class_key, mode_override="formula", root_dir=sb)

            for mode, out_path in (("values", out_values), ("formula", out_formula)):
                assert out_path.is_file()
                assert out_path.parent == sb / "output" / class_key
                wb = load_workbook(out_path, data_only=False)
                try:
                    ws = wb.active
                    assert ws.max_row >= 6
                    assert ws.cell(4, 2).value is not None
                    # Verify dynamic Excel AutoFilter covers Row 5..last student row across all columns up to Cả năm.
                    last_col_letter = get_column_letter(ws.max_column)
                    assert ws.auto_filter.ref == f"A5:{last_col_letter}{ws.max_row}"
                    # Verify dynamic yellow/red-bold Conditional Formatting exists on right score cols (no stale H6 J6 L6).
                    cf_sqrefs = {str(cf.sqref): list(cf.rules) for cf in ws.conditional_formatting}
                    assert "H6 J6 L6" not in cf_sqrefs
                    assert len(cf_sqrefs) >= 1
                    for sqref, rules in cf_sqrefs.items():
                        assert sqref.endswith(f":{sqref.split(':', 1)[0][:-1]}{ws.max_row}")
                        assert rules[0].dxf.font.bold is True
                        assert rules[0].dxf.font.color.rgb == "FFFF0000"
                        assert rules[0].dxf.fill.fgColor.rgb == "FFFFFF00"
                    if "Kiem_tra" in wb.sheetnames:
                        audit_ws = wb["Kiem_tra"]
                        assert audit_ws.auto_filter.ref == f"A1:G{max(1, audit_ws.max_row)}"
                    # Verify empty HK2 semester never drags down Year GPA compared to HK1 GPA.
                    sum_year_col = ws.max_column
                    sum_hk2_col = sum_year_col - 1
                    sum_hk1_col = sum_year_col - 2
                    for r in range(6, ws.max_row + 1):
                        hk1_val = ws.cell(r, sum_hk1_col).value
                        hk2_val = ws.cell(r, sum_hk2_col).value
                        year_val = ws.cell(r, sum_year_col).value
                        if hk2_val in (None, ""):
                            assert year_val == hk1_val, (
                                f"{class_key} ({mode}) row {r}: year={year_val!r} != hk1={hk1_val!r}"
                            )
                finally:
                    wb.close()

        assert sandbox_path is not None
        assert not sandbox_path.exists()
