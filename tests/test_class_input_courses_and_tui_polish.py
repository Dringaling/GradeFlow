"""Failed-first tests for per-class input_courses scoping in {class}.toml, menus 6 & 7."""

from __future__ import annotations

from pathlib import Path
import shutil
from unittest.mock import patch

from openpyxl import Workbook
import pytest

from gradeflow.cli import handle_courses, handle_curriculum, handle_import
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    ensure_class_config,
    load_class_config,
    save_class_config,
    save_courses_catalog,
    sync_class_input_courses,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _create_score_sheet(file_path: Path, course_code: str, course_name: str, score: float = 8.0) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.cell(1, 1, "BẢNG ĐIỂM HỌC PHẦN")
    ws.cell(2, 1, f"HỌC PHẦN: {course_name}")
    ws.cell(3, 1, f"ĐỐI TƯỢNG: {course_code}.2526.TEST1")
    ws.cell(5, 1, "STT")
    ws.cell(5, 2, "Mã SV")
    ws.cell(5, 3, "Họ và tên")
    ws.cell(5, 4, "Ngày sinh")
    ws.cell(5, 5, "Tổ")
    ws.cell(5, 6, "Lớp")
    ws.cell(5, 7, "ĐIỂM HP")
    ws.cell(6, 1, 1)
    ws.cell(6, 2, "SV001")
    ws.cell(6, 3, "Nguyễn Văn An")
    ws.cell(6, 4, "01/01/2005")
    ws.cell(6, 5, "1")
    ws.cell(6, 6, "TEST1")
    ws.cell(6, 7, score)
    wb.save(file_path)
    return file_path


def _setup_workspace(tmp_path: Path) -> Path:
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "input" / "TEST1").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "config" / "rules.example.toml", tmp_path / "config" / "rules.toml")
    return tmp_path


def test_class_config_persists_input_courses_and_sync_prunes_stale_curriculum(tmp_path: Path) -> None:
    """input_courses persists in [curriculum] and sync_class_input_courses prunes hk1/hk2."""
    cfg_path = tmp_path / "TEST1.toml"
    created, was_created = ensure_class_config(
        cfg_path,
        "TEST1",
        course_types=[("MONA", "numeric"), ("MONB", "pass_fail")],
    )
    assert was_created is True
    assert created.input_courses == ["MONA", "MONB"]
    assert created.hk1 == ["MONA", "MONB"]

    cfg = ClassConfig(
        class_key="TEST1",
        hk1=["MONA", "OLD01"],
        hk2=["OLD02"],
        input_courses=["MONA", "OLD01", "OLD02"],
    )
    save_class_config(cfg_path, cfg)
    reloaded = load_class_config(cfg_path)
    assert reloaded.input_courses == ["MONA", "OLD01", "OLD02"]

    synced, removed = sync_class_input_courses(cfg_path, "TEST1", ["MONA", "MONB", "MONA"])
    assert synced.input_courses == ["MONA", "MONB"]
    assert synced.hk1 == ["MONA"]
    assert synced.hk2 == []
    assert removed == ["OLD01", "OLD02"]


def test_handle_import_syncs_input_courses_and_warns_removed_curriculum_courses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """handle_import overwrites input_courses from input/, prunes stale hk1/hk2, and prints notice box."""
    ws = _setup_workspace(tmp_path)
    save_courses_catalog(
        ws / "config" / "courses.toml",
        {
            "MONA": CourseEntry("MONA", "MÔN A", "Môn A", credits=2.0),
            "MONB": CourseEntry("MONB", "MÔN B", "Môn B", credits=3.0),
            "OLD01": CourseEntry("OLD01", "MÔN CŨ 1", "Môn cũ 1", credits=2.0),
            "OLD02": CourseEntry("OLD02", "MÔN CŨ 2", "Môn cũ 2", credits=2.0),
        },
    )
    save_class_config(
        ws / "config" / "classes" / "TEST1.toml",
        ClassConfig(
            class_key="TEST1",
            hk1=["MONA", "OLD01"],
            hk2=["OLD02"],
            input_courses=["MONA", "OLD01", "OLD02"],
        ),
    )
    _create_score_sheet(ws / "input" / "TEST1" / "MONA.xlsx", "MONA", "MÔN A")
    _create_score_sheet(ws / "input" / "TEST1" / "MONB.xlsx", "MONB", "MÔN B")

    rc = handle_import(class_key="TEST1", root_dir=ws)
    assert rc == 0

    cfg = load_class_config(ws / "config" / "classes" / "TEST1.toml")
    assert cfg.input_courses == ["MONA", "MONB"]
    assert cfg.hk1 == ["MONA"]
    assert cfg.hk2 == []

    out = capsys.readouterr().out
    assert "╔" in out
    assert "OLD01" in out and "OLD02" in out


def test_menu6_and_menu7_show_only_class_input_courses_not_other_classes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Menus 6 & 7 display strictly input_courses, hide OTHER01/STALE, and prune STALE from hk1."""
    ws = _setup_workspace(tmp_path)
    save_courses_catalog(
        ws / "config" / "courses.toml",
        {
            "MONA": CourseEntry("MONA", "MÔN A", "Môn A", credits=2.0),
            "MONB": CourseEntry("MONB", "MÔN B", "Môn B", credits=3.0),
            "OTHER01": CourseEntry("OTHER01", "MÔN LỚP KHÁC", "Môn khác", credits=2.0),
            "STALE": CourseEntry("STALE", "MÔN CŨ", "Môn cũ", credits=2.0),
        },
    )
    save_class_config(
        ws / "config" / "classes" / "TEST1.toml",
        ClassConfig(
            class_key="TEST1",
            hk1=["MONA", "STALE"],
            hk2=[],
            input_courses=["MONA", "MONB"],
        ),
    )

    seen_menu6: list[str] = []

    def fake_one_m6(items: list[str], **_kw) -> str:
        seen_menu6.extend(row.split("\t", 1)[0] for row in items)
        return "back\t"

    with patch("gradeflow.cli.fzf_select_one", side_effect=fake_one_m6):
        assert handle_courses(class_key="TEST1", root_dir=ws) == 0

    assert set(c for c in seen_menu6 if c != "back") == {"MONA", "MONB"}
    assert "OTHER01" not in seen_menu6
    assert "STALE" not in seen_menu6

    cleaned = load_class_config(ws / "config" / "classes" / "TEST1.toml")
    assert cleaned.hk1 == ["MONA"]
    assert "STALE" in capsys.readouterr().out

    seen_menu7: list[str] = []
    sub_choices = iter(["hk1\t", "back\t"])

    def fake_multi_m7(items: list[str], **_kw) -> list[str]:
        seen_menu7.extend(row.split("\t", 1)[0] for row in items)
        return ["MONA\t"]

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(sub_choices)),
        patch("gradeflow.cli.fzf_select_multi", side_effect=fake_multi_m7),
        patch("gradeflow.cli.gum_confirm", return_value=False),
    ):
        assert handle_curriculum(class_key="TEST1", root_dir=ws) == 0

    assert set(seen_menu7) == {"MONA", "MONB"}
    assert "OTHER01" not in seen_menu7
    assert "STALE" not in seen_menu7


def test_menu6_and_menu7_auto_sync_input_courses_from_input_when_missing(tmp_path: Path) -> None:
    """When input_courses is missing, menus 6 & 7 auto-scan input/<class_key>/ and persist it."""
    ws = _setup_workspace(tmp_path)
    save_courses_catalog(
        ws / "config" / "courses.toml",
        {
            "MONA": CourseEntry("MONA", "MÔN A", "Môn A", credits=2.0),
            "MONB": CourseEntry("MONB", "MÔN B", "Môn B", credits=3.0),
            "OTHER01": CourseEntry("OTHER01", "MÔN LỚP KHÁC", "Môn khác", credits=2.0),
        },
    )
    save_class_config(
        ws / "config" / "classes" / "TEST1.toml",
        ClassConfig(class_key="TEST1", hk1=["MONA"], hk2=[]),
    )
    _create_score_sheet(ws / "input" / "TEST1" / "MONA.xlsx", "MONA", "MÔN A")
    _create_score_sheet(ws / "input" / "TEST1" / "MONB.xlsx", "MONB", "MÔN B")

    seen_menu7: list[str] = []
    sub_choices = iter(["hk1\t", "back\t"])

    def fake_multi(items: list[str], **_kw) -> list[str]:
        seen_menu7.extend(row.split("\t", 1)[0] for row in items)
        return ["MONA\t"]

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(sub_choices)),
        patch("gradeflow.cli.fzf_select_multi", side_effect=fake_multi),
        patch("gradeflow.cli.gum_confirm", return_value=False),
    ):
        assert handle_curriculum(class_key="TEST1", root_dir=ws) == 0

    reloaded = load_class_config(ws / "config" / "classes" / "TEST1.toml")
    assert reloaded.input_courses == ["MONA", "MONB"]
    assert set(seen_menu7) == {"MONA", "MONB"}
    assert "OTHER01" not in seen_menu7


def test_menu6_and_menu7_strictly_report_empty_when_no_input_courses_and_no_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """When input_courses is empty and input/<class_key>/ has no .xlsx files, menus 6 & 7 report empty."""
    ws = _setup_workspace(tmp_path)
    save_courses_catalog(
        ws / "config" / "courses.toml",
        {"OTHER01": CourseEntry("OTHER01", "MÔN LỚP KHÁC", "Môn khác", credits=2.0)},
    )
    save_class_config(
        ws / "config" / "classes" / "TEST1.toml",
        ClassConfig(class_key="TEST1", hk1=[], hk2=[]),
    )

    with patch("gradeflow.cli.fzf_select_one") as mock_fzf:
        assert handle_courses(class_key="TEST1", root_dir=ws) == 0
        mock_fzf.assert_not_called()
    out6 = capsys.readouterr().out
    assert "import" in out6.lower()

    with patch("gradeflow.cli.fzf_select_one") as mock_fzf:
        assert handle_curriculum(class_key="TEST1", root_dir=ws) == 0
        mock_fzf.assert_not_called()
    out7 = capsys.readouterr().out
    assert "import" in out7.lower()
