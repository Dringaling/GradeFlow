"""Failed-first tests for Module 022: add-class flow, live fzf scan, per-class output dir + migration, and open-folder prompt."""

from __future__ import annotations

from decimal import Decimal
import io
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import MagicMock, patch

import pytest

from gradeflow.calculator import CalculatedCourseCell, CalculatedStudentRow, ClassReport
from gradeflow.cli import (
    _handle_add_new_class,
    _run_interactive_menu,
    handle_export,
    validate_new_class_name,
)
from gradeflow.config import ClassConfig, CourseEntry, OutputConfig, save_class_config, save_courses_catalog
from gradeflow.db import (
    connect_database,
    initialize_schema,
    insert_exam_record,
    insert_import_batch,
    upsert_course,
    upsert_student,
)
from gradeflow.exporter import export_class_report, migrate_stray_output_files
from gradeflow.messages import cli as cli_messages
from gradeflow.tui_fzf import fzf_select_one_live, gum_confirm, open_directory_in_file_manager

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_validate_and_normalize_new_class_name() -> None:
    """Class name must be ASCII alphanumeric only, auto-uppercased, and reject reserved/invalid names."""
    assert validate_new_class_name("phcnk3") == (True, "PHCNK3")
    assert validate_new_class_name("  Lop12A ") == (True, "LOP12A")
    assert validate_new_class_name("K32026") == (True, "K32026")

    for bad in ("", "   ", "PHCN-K3", "PHCN_K3", "Lớp 1", "../hack", ".hidden", "class_example", "CLASS_EXAMPLE", "a b"):
        ok, _ = validate_new_class_name(bad)
        assert not ok, f"Expected invalid class name: {bad!r}"


def test_add_new_class_flow_retries_invalid_name_creates_structure_and_opens_folder(tmp_path: Path) -> None:
    """Invalid names loop with Vietnamese error; valid name auto-upcases, creates dirs/guides, confirms default=True, and opens folder."""
    (tmp_path / "input" / "class_example" / "output_example").mkdir(parents=True)
    (tmp_path / "input" / "class_example" / "HUONG_DAN.txt").write_text("root guide", encoding="utf-8")
    (tmp_path / "input" / "class_example" / "output_example" / "HUONG_DAN.txt").write_text("ex guide", encoding="utf-8")

    inputs = iter(["PHCN-K3", "lớp 1", "phcnk3"])
    opened_paths: list[Path] = []
    confirm_calls: list[tuple[str, bool]] = []

    def fake_confirm(prompt: str, *, default: bool = True, **_kw) -> bool:
        confirm_calls.append((prompt, default))
        return True

    with (
        patch("gradeflow.cli.gum_input", side_effect=lambda *_a, **_kw: next(inputs)),
        patch("gradeflow.cli.gum_confirm", side_effect=fake_confirm),
        patch("gradeflow.cli.open_directory_in_file_manager", side_effect=lambda p: (opened_paths.append(p), True)[1]),
    ):
        created = _handle_add_new_class(tmp_path, "input")

    assert created == "PHCNK3"
    cls_dir = tmp_path / "input" / "PHCNK3"
    assert cls_dir.is_dir()
    assert (cls_dir / "output_example").is_dir()
    assert (cls_dir / "HUONG_DAN.txt").read_text(encoding="utf-8") == "root guide"
    assert (cls_dir / "output_example" / "HUONG_DAN.txt").read_text(encoding="utf-8") == "ex guide"
    assert len(confirm_calls) == 1
    assert confirm_calls[0][1] is True
    assert opened_paths == [cls_dir]

    # Running again for an already-existing class folder still ensures output_example and offers to open it.
    opened_paths.clear()
    with (
        patch("gradeflow.cli.gum_input", return_value="phcnk3"),
        patch("gradeflow.cli.gum_confirm", return_value=True),
        patch("gradeflow.cli.open_directory_in_file_manager", side_effect=lambda p: (opened_paths.append(p), True)[1]),
    ):
        again = _handle_add_new_class(tmp_path, "input")
    assert again == "PHCNK3"
    assert opened_paths == [cls_dir]


def test_interactive_all_and_import_show_add_class_first_even_when_empty_and_return_to_menu(
    tmp_path: Path,
) -> None:
    """When input/ has no classes yet, all/import still open picker with add_class first and loop back to main menu."""
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "input").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    seen_live_initial_items: list[list[str]] = []
    main_choices = iter(["all\t", "import\t", "exit\t"])
    class_choices = iter(["add_class\t", "back\t"])

    def fake_fzf_one(items: list[str], **_kw) -> str:
        return next(main_choices)

    def fake_fzf_live(initial_items: list[str], _poll_fn, **kwargs) -> str:
        seen_live_initial_items.append(list(initial_items))
        assert kwargs.get("preview_cmd") is not None
        return next(class_choices)

    add_calls: list[str] = []
    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=fake_fzf_one),
        patch("gradeflow.cli.fzf_select_one_live", side_effect=fake_fzf_live),
        patch("gradeflow.cli._handle_add_new_class", side_effect=lambda *_a, **_kw: (add_calls.append("added"), "NEW1")[1]),
    ):
        rc = _run_interactive_menu(tmp_path)

    assert rc == 0
    assert len(seen_live_initial_items) == 2
    for items in seen_live_initial_items:
        assert items[0].startswith("add_class\t")
        assert items[-1].startswith("back\t")
    assert add_calls == ["added"]
    assert "add_class" in cli_messages.CLASS_PICKER_PREVIEWS


def test_fzf_select_one_live_streams_newly_added_classes(tmp_path: Path) -> None:
    """fzf_select_one_live writes initial items and streams newly appearing classes from poll callback."""
    written_chunks: list[str] = []

    class FakeStdin(io.StringIO):
        def write(self, s: str) -> int:
            written_chunks.append(s)
            return super().write(s)

    class FakePopen:
        def __init__(self, cmd, **_kwargs):
            self.cmd = cmd
            self.stdin = FakeStdin()
            self.stdout = io.StringIO("NEWCLS\tNEWCLS\n")
            self.returncode: int | None = None
            self._polls = 0

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            # Stay alive briefly so the background poller runs at least twice.
            time.sleep(0.12)
            self.returncode = 0
            return 0

    poll_state = iter([
        ["PHCNK3\tPHCNK3"],
        ["PHCNK3\tPHCNK3", "NEWCLS\tNEWCLS"],
        ["PHCNK3\tPHCNK3", "NEWCLS\tNEWCLS"],
    ])

    def fake_poll() -> list[str]:
        try:
            return next(poll_state)
        except StopIteration:
            return ["PHCNK3\tPHCNK3", "NEWCLS\tNEWCLS"]

    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.Popen", side_effect=FakePopen),
    ):
        picked = fzf_select_one_live(
            ["add_class\t+ Thêm lớp mới", "PHCNK3\tPHCNK3"],
            fake_poll,
            poll_interval=0.03,
            prompt="Chọn lớp > ",
            root_dir=tmp_path,
        )

    assert picked == "NEWCLS\tNEWCLS"
    joined = "".join(written_chunks)
    assert "add_class\t+ Thêm lớp mới\n" in joined
    assert "PHCNK3\tPHCNK3\n" in joined
    assert "NEWCLS\tNEWCLS\n" in joined


def _make_sample_report(class_key: str = "XNTHK3") -> ClassReport:
    return ClassReport(
        class_config=ClassConfig(class_key=class_key, hk1=["M1"], hk2=[], no_gpa=[]),
        course_labels={"M1": "Môn 1"},
        course_credits={"M1": Decimal("3")},
        hk1_credits=Decimal("3"),
        hk2_credits=Decimal("0"),
        year_credits=Decimal("3"),
        students=[
            CalculatedStudentRow(
                student_id="SV01",
                full_name="Nguyễn Văn A",
                group_no="01",
                class_label=class_key,
                dob="2008-01-01",
                course_cells={"M1": CalculatedCourseCell("M1", "", Decimal("8.0"))},
                hk1_gpa=Decimal("8.0"),
                hk2_gpa=None,
                year_gpa=Decimal("8.0"),
            )
        ],
        graded_courses={"M1"},
        course_types={"M1": "numeric"},
    )


def test_export_writes_into_per_class_subdir_and_migrates_all_stray_files_without_overwrite(
    tmp_path: Path,
) -> None:
    """export_class_report moves stray root files for ALL classes into output/<cls>/ without overwriting, then numbers cleanly."""
    output_dir = tmp_path / "output"
    (output_dir / "XNTHK3").mkdir(parents=True)

    # Pre-existing file inside output/XNTHK3/
    existing_in_sub = output_dir / "XNTHK3" / "XNTHK3_20261228_01.xlsx"
    existing_in_sub.write_bytes(b"existing-in-subdir")

    # Stray files sitting directly at root output/ (both XNTHK3 colliding with _01 AND PHCNK3!)
    stray_xn = output_dir / "XNTHK3_20261228_01.xlsx"
    stray_xn.write_bytes(b"stray-xn-content")
    stray_ph = output_dir / "PHCNK3_20261228_01.xlsx"
    stray_ph.write_bytes(b"stray-ph-content")
    temp_lock = output_dir / "~$XNTHK3_20261228_01.xlsx"
    temp_lock.write_bytes(b"lock-ignore")

    out_cfg = OutputConfig(
        value_mode="values",
        recalc_with_libreoffice=False,
        filename_pattern="{class_key}_{date}_{count:02d}.xlsx",
        sheet_name_pattern="{class_key}",
        include_audit_sheet=False,
        sort_students_by=["group_no", "full_name", "student_id"],
    )
    out_path = export_class_report(
        _make_sample_report("XNTHK3"),
        REPO_ROOT / "templates" / "output_template.xlsx",
        output_dir,
        out_cfg,
        date_str="20261228",
    )

    # Original file inside output/XNTHK3/_01 MUST NOT be overwritten.
    assert existing_in_sub.read_bytes() == b"existing-in-subdir"
    # Stray XN file moved cleanly to _02 (auto-incremented to avoid collision).
    assert not stray_xn.exists()
    assert (output_dir / "XNTHK3" / "XNTHK3_20261228_02.xlsx").read_bytes() == b"stray-xn-content"
    # Stray PHCNK3 file also moved into its own per-class directory!
    assert not stray_ph.exists()
    assert (output_dir / "PHCNK3" / "PHCNK3_20261228_01.xlsx").read_bytes() == b"stray-ph-content"
    # Temp lock file untouched.
    assert temp_lock.exists()
    # Newly exported file sits inside output/XNTHK3/ with counter _03!
    assert out_path == output_dir / "XNTHK3" / "XNTHK3_20261228_03.xlsx"
    assert out_path.is_file()


def test_open_directory_command_cross_platform_and_post_export_prompt(tmp_path: Path) -> None:
    """Verify gum_confirm --default flag, cross-platform opener commands, and post-export interactive prompt."""
    # 1) gum_confirm passes --default=true / --default=false
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "gum"),
        patch(
            "gradeflow.tui_fzf.subprocess.run",
            return_value=subprocess.CompletedProcess(args=["gum"], returncode=0),
        ) as mock_run,
    ):
        assert gum_confirm("Mở thư mục?", default=True, root_dir=tmp_path) is True
        assert "--default=true" in mock_run.call_args[0][0]
        assert gum_confirm("Xóa?", default=False, root_dir=tmp_path) is True
        assert "--default=false" in mock_run.call_args[0][0]

    # 2) Cross-platform open_directory_in_file_manager commands
    target_dir = tmp_path / "output" / "PHCNK3"
    target_dir.mkdir(parents=True)

    with patch.object(sys, "platform", "linux"), patch(
        "gradeflow.tui_fzf.shutil.which", return_value="/usr/bin/xdg-open"
    ), patch("gradeflow.tui_fzf.subprocess.Popen") as mock_popen:
        assert open_directory_in_file_manager(target_dir) is True
        assert mock_popen.call_args[0][0] == ["/usr/bin/xdg-open", str(target_dir)]

    with patch.object(sys, "platform", "linux"), patch("gradeflow.tui_fzf.shutil.which", return_value=None):
        assert open_directory_in_file_manager(target_dir) is False

    with patch.object(sys, "platform", "darwin"), patch("gradeflow.tui_fzf.subprocess.Popen") as mock_popen:
        assert open_directory_in_file_manager(target_dir) is True
        assert mock_popen.call_args[0][0] == ["open", str(target_dir)]

    with patch.object(sys, "platform", "win32"), patch("gradeflow.tui_fzf.os.startfile", create=True) as mock_start:
        assert open_directory_in_file_manager(target_dir) is True
        mock_start.assert_called_once_with(str(target_dir))

    # 3) Post-export prompt: runs when TTY & no_open=False; skipped when non-TTY or no_open=True
    ws = tmp_path / "ws"
    (ws / "config" / "classes").mkdir(parents=True)
    (ws / "templates").mkdir(parents=True)
    (ws / "templates" / "output_template.xlsx").write_bytes(
        (REPO_ROOT / "templates" / "output_template.xlsx").read_bytes()
    )
    (ws / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        ws / "config" / "courses.toml",
        {"M1": CourseEntry("M1", "Môn 1", "Môn 1", credits=3.0)},
    )
    save_class_config(
        ws / "config" / "classes" / "TEST1.toml",
        ClassConfig(class_key="TEST1", hk1=["M1"], hk2=[], no_gpa=[]),
    )
    conn = connect_database(ws / "data" / "TEST1" / "grades.db")
    initialize_schema(conn)
    upsert_course(conn, "M1", "Môn 1", "Môn 1", 3.0, "numeric", True)
    upsert_student(conn, "SV01", "Nguyễn Văn A", group_no="01", source_priority=30)
    b1 = insert_import_batch(conn, class_key="TEST1", file_role="score_sheet", file_name="m1.xlsx", file_sha256="h1", course_code="M1", attempt_no=1)
    insert_exam_record(conn, batch_id=b1, class_key="TEST1", student_id="SV01", course_code="M1", attempt_no=1, exam_date="2026-10-01", score_hp=8.0, status="passed")
    conn.commit()
    conn.close()

    opened: list[Path] = []
    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_confirm", return_value=True) as mock_confirm,
        patch("gradeflow.cli.open_directory_in_file_manager", side_effect=lambda p: (opened.append(p), True)[1]),
    ):
        out_path = handle_export(class_key="TEST1", mode_override="values", root_dir=ws, no_open=False)

    assert out_path.parent == ws / "output" / "TEST1"
    assert mock_confirm.call_count == 1
    assert mock_confirm.call_args.kwargs.get("default") is True
    assert opened == [ws / "output" / "TEST1"]

    # With no_open=True -> never prompts or opens
    with (
        patch("gradeflow.cli.sys.stdin.isatty", return_value=True),
        patch("gradeflow.cli.gum_confirm", side_effect=AssertionError("must not prompt when no_open=True")),
    ):
        handle_export(class_key="TEST1", mode_override="values", root_dir=ws, no_open=True)
