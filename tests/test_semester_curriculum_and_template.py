"""Failed-first tests for Module 023: semester curriculum menu (HK1/HK2), no_gpa removal, and 17-col split no_gpa template."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

from openpyxl import load_workbook
import pytest

from gradeflow.calculator import CalculatedCourseCell, CalculatedStudentRow, ClassReport
from gradeflow.cli import _format_curriculum_confirm_table, handle_curriculum, main
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    OutputConfig,
    ensure_class_config,
    load_class_config,
    save_class_config,
    save_courses_catalog,
)
from gradeflow.exporter import export_class_report
from gradeflow.messages import cli as cli_messages
from gradeflow.tui_fzf import fzf_select_multi

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_split_nogpa_report(*, include_hk2_pf: bool = False) -> ClassReport:
    hk1 = ["LANG01", "MILI01", "PHYL00"]  # MILI01 is pass_fail -> hk1_no_gpa (GREEN)
    hk2 = ["IT01", "GDTC12"] if include_hk2_pf else ["IT01"]  # GDTC12 is pass_fail -> hk2_no_gpa (PEACH)
    all_codes = [*hk1, *hk2]
    course_types = {
        "LANG01": "numeric",
        "MILI01": "pass_fail",
        "PHYL00": "numeric",
        "IT01": "numeric",
        "GDTC12": "pass_fail",
    }
    credits = {
        "LANG01": Decimal("3"),
        "MILI01": None,
        "PHYL00": Decimal("3"),
        "IT01": Decimal("2"),
        "GDTC12": None,
    }
    labels = {
        "LANG01": "Ngoại ngữ 1",
        "MILI01": "GDQP 1",
        "PHYL00": "Triết học",
        "IT01": "Tin học",
        "GDTC12": "GDTC I,II",
    }
    cells = {
        "LANG01": CalculatedCourseCell("LANG01", "", Decimal("7.0")),
        "MILI01": CalculatedCourseCell("MILI01", "", "KĐ"),
        "PHYL00": CalculatedCourseCell("PHYL00", "", Decimal("8.0")),
        "IT01": CalculatedCourseCell("IT01", "", Decimal("6.0")),
        "GDTC12": CalculatedCourseCell("GDTC12", "", "Đ"),
    }
    return ClassReport(
        class_config=ClassConfig(
            class_key="PHCNK3",
            display_title="Bảng điểm lớp PHCNK3",
            hk1_header="TBC Kỳ 1",
            hk2_header="TBC Kỳ 2",
            year_header="Cả năm",
            hk1=hk1,
            hk2=hk2,
        ),
        course_labels={c: labels[c] for c in all_codes},
        course_credits={c: credits[c] for c in all_codes},
        hk1_credits=Decimal("6"),
        hk2_credits=Decimal("2"),
        year_credits=Decimal("8"),
        students=[
            CalculatedStudentRow(
                student_id="SV01",
                full_name="Nguyễn Văn A",
                group_no="01",
                class_label="PHCNK3",
                dob="2008-01-01",
                course_cells={c: cells[c] for c in all_codes},
                hk1_gpa=Decimal("7.5"),
                hk2_gpa=Decimal("6.0"),
                year_gpa=Decimal("7.1"),
            )
        ],
        graded_courses=set(all_codes),
        course_types={c: course_types[c] for c in all_codes},
        pass_threshold=Decimal("4.0"),
    )


def test_exporter_17col_template_splits_hk1_and_hk2_nogpa_with_matching_colors_and_hides_empty_nogpa(
    tmp_path: Path,
) -> None:
    """17-col template renders hk1_gpa(green) -> hk2_gpa(peach) -> hk1_no_gpa(green) -> hk2_no_gpa(peach), hiding empty no_gpa groups."""
    template = REPO_ROOT / "templates" / "output_template.xlsx"
    out_cfg = OutputConfig(
        value_mode="formula",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=False,
        sort_students_by=["group_no", "full_name", "student_id"],
    )

    # Case 1: hk1_no_gpa has MILI01, hk2_no_gpa is EMPTY (must be omitted!)
    # Expected cols: G:H=LANG01(green), I:J=PHYL00(green), K:L=IT01(peach), M:N=MILI01(green), O=TBC HK1, P=TBC HK2, Q=Cả năm
    out_path = export_class_report(
        _make_split_nogpa_report(include_hk2_pf=False),
        template,
        tmp_path / "case1",
        out_cfg,
        mode_override="formula",
        date_str="20261228",
    )
    wb = load_workbook(out_path, data_only=False)
    try:
        ws = wb.active
        assert ws.max_column == 17  # Q = Cả năm (hk2_no_gpa hidden!)
        assert ws.cell(4, 7).value == "Ngoại ngữ 1"
        assert ws.cell(4, 7).fill.fgColor.rgb == "FFC2D69B"
        assert ws.cell(4, 9).value == "Triết học"
        assert ws.cell(4, 9).fill.fgColor.rgb == "FFC2D69B"
        assert ws.cell(4, 11).value == "Tin học"
        assert ws.cell(4, 11).fill.fgColor.rgb == "FFFBD4B4"
        assert ws.cell(4, 13).value == "GDQP 1"
        assert ws.cell(4, 13).fill.fgColor.rgb == "FFC2D69B"  # HK1 green!
        assert ws.cell(5, 14).value is None  # no ĐVHT for pass_fail
        assert ws.cell(6, 14).value == "KĐ"
        # Summary headers at O(15), P(16), Q(17)
        assert ws.cell(4, 15).value == "TBC Kỳ 1"
        assert ws.cell(4, 15).fill.fgColor.rgb == "FFC2D69B"
        assert ws.cell(4, 16).value == "TBC Kỳ 2"
        assert ws.cell(4, 16).fill.fgColor.rgb == "FFFBD4B4"
        assert ws.cell(4, 17).value == "Cả năm"
        # GPA formulas must only cover GPA columns (G..J for HK1, K..L for HK2, G..L for Year — NOT M:N!)
        assert ws.cell(5, 15).value == "=SUM(G5:J5)"
        assert ws.cell(5, 16).value == "=SUM(K5:L5)"
        assert ws.cell(6, 15).value == '=IFERROR(SUMPRODUCT(G6:J6,G5:J5)/O5,"")'
        assert ws.cell(6, 16).value == '=IFERROR(SUMPRODUCT(K6:L6,K5:L5)/P5,"")'
        assert ws.cell(6, 17).value == '=IFERROR(SUMPRODUCT(G6:L6,G5:L5)/Q5,"")'
        # Conditional formatting: N6 is pass_fail -> 'N6="KĐ"'
        cf_map = {str(cf.sqref): list(cf.rules) for cf in ws.conditional_formatting}
        assert cf_map["N6"][0].formula == ['N6="KĐ"']
    finally:
        wb.close()

    # Case 2: Both hk1_no_gpa (MILI01) AND hk2_no_gpa (GDTC12) present -> GDTC12 sits at O:P (peach), summary at Q,R,S (17,18,19)
    out_path2 = export_class_report(
        _make_split_nogpa_report(include_hk2_pf=True),
        template,
        tmp_path / "case2",
        out_cfg,
        mode_override="values",
        date_str="20261228",
    )
    wb2 = load_workbook(out_path2, data_only=False)
    try:
        ws2 = wb2.active
        assert ws2.max_column == 19
        assert ws2.cell(4, 13).value == "GDQP 1"
        assert ws2.cell(4, 13).fill.fgColor.rgb == "FFC2D69B"
        assert ws2.cell(4, 15).value == "GDTC I,II"
        assert ws2.cell(4, 15).fill.fgColor.rgb == "FFFBD4B4"  # HK2 peach!
        assert ws2.cell(4, 17).value == "TBC Kỳ 1"
        assert ws2.cell(4, 18).value == "TBC Kỳ 2"
        assert ws2.cell(4, 19).value == "Cả năm"
    finally:
        wb2.close()


def test_save_ensure_and_load_class_config_strip_no_gpa_and_example_toml_has_no_no_gpa(tmp_path: Path) -> None:
    """no_gpa is removed from example.toml, never written by save/ensure_class_config, and auto-stripped on load."""
    example_text = (REPO_ROOT / "config" / "classes" / "example.toml").read_text(encoding="utf-8")
    assert "no_gpa" not in example_text

    # ensure_class_config puts ALL courses (numeric + pass_fail) into hk1 and writes no no_gpa key.
    cls_path = tmp_path / "NEW1.toml"
    cfg, created = ensure_class_config(
        cls_path,
        "NEW1",
        course_types=[("LANG01", "numeric"), ("MILI01", "pass_fail")],
    )
    assert created is True
    assert cfg.hk1 == ["LANG01", "MILI01"]
    assert cfg.hk2 == []
    assert not hasattr(cfg, "no_gpa")
    assert "no_gpa" not in cls_path.read_text(encoding="utf-8")

    # Legacy file with no_gpa and empty hk2 -> folds into hk1 and rewrites cleanly without no_gpa.
    legacy_hk1_path = tmp_path / "LEGACY1.toml"
    legacy_hk1_path.write_text(
        '[meta]\nclass_key = "LEGACY1"\n\n[curriculum]\nhk1 = ["LANG01"]\nhk2 = []\nno_gpa = ["MILI01"]\n',
        encoding="utf-8",
    )
    loaded1 = load_class_config(legacy_hk1_path)
    assert loaded1.hk1 == ["LANG01", "MILI01"]
    assert loaded1.hk2 == []
    assert "no_gpa" not in legacy_hk1_path.read_text(encoding="utf-8")

    # Legacy file with no_gpa and non-empty hk2 -> folds into hk2 and rewrites cleanly without no_gpa.
    legacy_hk2_path = tmp_path / "LEGACY2.toml"
    legacy_hk2_path.write_text(
        '[meta]\nclass_key = "LEGACY2"\n\n[curriculum]\nhk1 = ["LANG01"]\nhk2 = ["IT01"]\nno_gpa = ["GDTC12"]\n',
        encoding="utf-8",
    )
    loaded2 = load_class_config(legacy_hk2_path)
    assert loaded2.hk1 == ["LANG01"]
    assert loaded2.hk2 == ["IT01", "GDTC12"]
    assert "no_gpa" not in legacy_hk2_path.read_text(encoding="utf-8")


def test_fzf_select_multi_passes_load_preselect_bind_delimiter_and_header_guide(tmp_path: Path) -> None:
    """fzf_select_multi supports delimiter, preselected_indices via load:pos(i)+select, tall mode, and Tab/Enter/Esc hint."""
    fake_res = MagicMock(returncode=0, stdout="PHYL00\tTriết học\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        selected = fzf_select_multi(
            ["__clear__\t(Để trống)", "PHYL00\tTriết học", "LANG01\tNgoại ngữ 1"],
            prompt="HK1 > ",
            header="Chọn môn HK1",
            preselected_indices=[2, 3],
            tall=True,
            root_dir=tmp_path,
        )
    assert selected == ["PHYL00\tTriết học"]
    cmd = mock_run.call_args[0][0]
    assert "--multi" in cmd
    assert "--delimiter" in cmd and "\t" in cmd
    assert "--with-nth" in cmd and "2.." in cmd
    from gradeflow.tui_fzf import resolve_fzf_height
    assert f"--height={resolve_fzf_height(tmp_path)}" in cmd
    assert "--min-height=22" in cmd
    assert "--bind" in cmd
    bind_val = cmd[cmd.index("--bind") + 1]
    assert bind_val == "load:pos(2)+select+pos(3)+select+pos(1)"
    header_val = cmd[cmd.index("--header") + 1]
    assert "Tab" in header_val
    assert "Enter" in header_val
    assert "Esc" in header_val


def test_curriculum_interactive_cross_hides_semesters_preserves_order_clears_and_confirms_two_col_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Interactive curriculum submenu pre-selects saved courses, cross-hides HK1<->HK2, confirms 2-col aligned table, and handles __clear__."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    long_name = "TRIẾT HỌC MÁC - LÊ NIN VÀ LỊCH SỬ TƯ TƯỞNG CHÍNH TRỊ RẤT DÀI"
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "LANG01": CourseEntry("LANG01", "NGOẠI NGỮ 1", "Ngoại ngữ 1", credits=3.0, output_alias="Ngoại ngữ 1"),
            "MILI01": CourseEntry("MILI01", "GIÁO DỤC QUỐC PHÒNG 1", "GDQP 1", score_type="pass_fail", is_gpa_counted=False),
            "PHYL00": CourseEntry("PHYL00", long_name, long_name, credits=3.0),
            "IT01": CourseEntry("IT01", "TIN HỌC CƠ BẢN", "Tin học cơ bản", credits=2.0),
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "PHCNK3.toml",
        ClassConfig(
            class_key="PHCNK3",
            hk1=["LANG01", "MILI01"],
            hk2=["IT01"],
            input_courses=["LANG01", "MILI01", "PHYL00", "IT01"],
        ),
    )

    # Check confirmation table formatting (2 columns, aligned, truncated with ellipsis for long name)
    table_text = _format_curriculum_confirm_table(
        1,
        ["PHYL00", "MILI01"],
        {"PHYL00": long_name, "MILI01": "GIÁO DỤC QUỐC PHÒNG 1"},
        name_width=32,
    )
    lines = table_text.splitlines()
    assert lines[0] == "Danh sách môn của HK1:"
    assert "…" in lines[1] and "PHYL00" in lines[1]
    assert "MILI01" in lines[2]
    # Right column codes align at exact same starting column offset!
    assert lines[1].index("PHYL00") == lines[2].index("MILI01")

    # Simulate interactive flow:
    # 1) Pick HK1 -> verify IT01 (in HK2) is hidden, preselected=[1, 2] for [LANG01, MILI01], choose [PHYL00, MILI01, LANG01] -> confirm True
    # 2) Pick HK2 -> verify PHYL00, MILI01, LANG01 (now in HK1) are hidden -> pick IT01 -> confirm True
    # 3) Pick reset_hk2 -> confirm True -> HK2 becomes [] with explicit Vietnamese reset prompt
    # 4) Pick reset_hk1 -> confirm False -> HK1 remains untouched!
    # 5) Pick back -> exit
    submenu_seen: list[list[str]] = []
    submenu_choices = iter(["hk1\t", "hk2\t", "reset_hk2\t", "reset_hk1\t", "back\t"])
    multi_calls: list[dict] = []
    multi_returns = iter([
        ["PHYL00\t", "MILI01\t", "LANG01\t"],
        ["IT01\t"],
    ])
    confirm_calls: list[tuple[str, bool]] = []
    confirm_answers = iter([True, True, True, False])

    def fake_one(items: list[str], **_kw) -> str:
        submenu_seen.append(list(items))
        return next(submenu_choices)

    def fake_multi(items: list[str], **kwargs) -> list[str]:
        multi_calls.append({"items": list(items), **kwargs})
        return next(multi_returns)

    def fake_confirm(msg: str, *, default: bool = True, **_kw) -> bool:
        confirm_calls.append((msg, default))
        return next(confirm_answers)

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=fake_one),
        patch("gradeflow.cli.fzf_select_multi", side_effect=fake_multi),
        patch("gradeflow.cli.gum_confirm", side_effect=fake_confirm),
    ):
        rc = handle_curriculum(class_key="PHCNK3", root_dir=tmp_path)

    assert rc == 0
    # Submenu exposes dedicated Reset HK1 and Reset HK2 options.
    submenu_keys = [row.split("\t", 1)[0] for row in submenu_seen[0]]
    assert submenu_keys == ["hk1", "hk2", "reset_hk1", "reset_hk2", "back"]

    # Call 1 (HK1): IT01 (in HK2) must be hidden; LANG01 & MILI01 preselected at [1, 2]; no __clear__ row
    hk1_keys = [row.split("\t", 1)[0] for row in multi_calls[0]["items"]]
    assert "__clear__" not in hk1_keys
    assert hk1_keys[:2] == ["LANG01", "MILI01"]
    assert "IT01" not in hk1_keys
    assert multi_calls[0]["preselected_indices"] == [1, 2]
    # Every course row displays both course name and course code!
    for row in multi_calls[0]["items"]:
        code, visible = row.split("\t", 1)
        assert code in visible

    # Call 2 (HK2): PHYL00, MILI01, LANG01 (in HK1) must be hidden; IT01 preselected at [1]
    hk2_keys = [row.split("\t", 1)[0] for row in multi_calls[1]["items"]]
    assert hk2_keys == ["IT01"]
    assert multi_calls[1]["preselected_indices"] == [1]

    # Verify reset prompts & default=True
    assert all(default is True for _, default in confirm_calls)
    assert "Sẽ reset/làm trống danh sách môn học đã chọn cho HK 2" in confirm_calls[2][0]
    assert "Sẽ reset/làm trống danh sách môn học đã chọn cho HK 1" in confirm_calls[3][0]

    out = capsys.readouterr().out
    assert "Danh sách môn của HK1:" in out
    assert "Danh sách môn của HK2:" in out

    saved = load_class_config(tmp_path / "config" / "classes" / "PHCNK3.toml")
    assert saved.hk1 == ["PHYL00", "MILI01", "LANG01"]
    assert saved.hk2 == []


def test_curriculum_cli_noninteractive_and_main_menu_option_7(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Main menu includes option 7 with 3-part preview, and `gradeflow curriculum --hk1/--hk2` works non-interactively."""
    assert cli_messages.MENU_CURRICULUM.startswith("curriculum\t7. ")
    assert "curriculum" in cli_messages.MENU_PREVIEWS
    preview_txt = cli_messages.MENU_PREVIEWS["curriculum"]
    assert "Mục đích:" in preview_txt and "Khi nào nên dùng:" in preview_txt and "Ví dụ:" in preview_txt
    assert "MONA" in preview_txt or "mônA" in preview_txt

    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "LANG01": CourseEntry("LANG01", "NGOẠI NGỮ 1", "Ngoại ngữ 1", credits=3.0),
            "MILI01": CourseEntry("MILI01", "GIÁO DỤC QUỐC PHÒNG 1", "GDQP 1", score_type="pass_fail", is_gpa_counted=False),
            "IT01": CourseEntry("IT01", "TIN HỌC", "Tin học", credits=2.0),
        },
    )
    monkeypatch.chdir(tmp_path)

    assert main(["curriculum", "PHCNK3", "--hk1", "MILI01,LANG01", "--hk2", "IT01"]) == 0
    cfg = load_class_config(tmp_path / "config" / "classes" / "PHCNK3.toml")
    assert cfg.hk1 == ["MILI01", "LANG01"]
    assert cfg.hk2 == ["IT01"]

    # Clear HK2 with empty string
    assert main(["curriculum", "PHCNK3", "--hk2", ""]) == 0
    assert load_class_config(tmp_path / "config" / "classes" / "PHCNK3.toml").hk2 == []

    # Overlap between HK1 and HK2 rejected with exit code 2
    assert main(["curriculum", "PHCNK3", "--hk1", "LANG01", "--hk2", "LANG01"]) == 2
