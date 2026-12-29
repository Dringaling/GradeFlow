"""Failed-first tests for Module 024: aligned fzf course columns and full-name preview (Menu 6 & Menu 7)."""

from __future__ import annotations

import base64
from pathlib import Path
import subprocess
import sys
import unicodedata
from unittest.mock import MagicMock, patch

import pytest

from gradeflow.cli import handle_courses, handle_curriculum
from gradeflow.config import ClassConfig, CourseEntry, save_class_config, save_courses_catalog
from gradeflow.tui_fzf import (
    build_inline_preview_cmd,
    encode_fzf_preview,
    format_aligned_columns,
    format_aligned_row,
    fzf_select_multi,
    fzf_select_one,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _decode_item_preview(item_line: str) -> str:
    parts = item_line.split("\t")
    assert len(parts) == 3
    return base64.urlsafe_b64decode(parts[2].encode("ascii")).decode("utf-8")


def _pipe_positions(text: str) -> list[int]:
    return [idx for idx, ch in enumerate(text) if ch == "│"]


def test_format_aligned_columns_pads_truncates_vietnamese_and_normalizes_nfd() -> None:
    """format_aligned_columns pads/truncates consistently across short, long, NFD, and whitespace-noisy Vietnamese strings."""
    nfd_name = unicodedata.normalize("NFD", "Giải phẫu học đại cương")
    rows = [
        ["Ngoại ngữ 1", "LANG01", "Điểm số (TBC)"],
        [nfd_name, "ANAT01", "Điểm số (TBC)"],
        ["TRIẾT HỌC MÁC - LÊ NIN VÀ\n  LỊCH SỬ TƯ TƯỞNG CHÍNH TRỊ RẤT DÀI", "PHYL00", "Đạt/KĐ"],
    ]
    formatted = format_aligned_columns(rows, (24, 10, 13))
    assert len(formatted) == 3

    # Every row aligns column separators at exact same visual positions.
    positions = [_pipe_positions(line) for line in formatted]
    assert positions[0] == positions[1] == positions[2]
    assert len(positions[0]) == 2

    # Long name is truncated with ellipsis; NFD string is normalized to NFC without shifting columns.
    assert "…" in formatted[2].split("│")[0]
    assert unicodedata.is_normalized("NFC", formatted[1])

    # Mismatched cell/width counts raise ValueError.
    with pytest.raises(ValueError):
        format_aligned_row(["A", "B"], (10, 10, 10))


def test_inline_preview_roundtrip_and_fzf_multi_preview_flags(tmp_path: Path) -> None:
    """Inline preview decodes full UTF-8 text cleanly, and fzf_select_multi passes preview + column_header + 3-field flags."""
    full_preview = "Tên đầy đủ: MÔN HỌC RẤT DÀI PHẦN ĐẦU GIỐNG NHAU - HỌC PHẦN 2\nMã môn: LONG02"
    encoded = encode_fzf_preview(full_preview)
    assert "\t" not in encoded and "\n" not in encoded and '"' not in encoded

    # Execute the generated preview command logic against a real 3-field line to verify end-to-end decoding.
    sample_line = f"LONG02\tMÔN HỌC RẤT DÀI… │ LONG02 │ Điểm số (TBC)\t{encoded}"
    preview_cmd = build_inline_preview_cmd()
    assert preview_cmd.endswith(" {}")
    # Run the Python one-liner directly with sample_line as argv[1]
    script_start = preview_cmd.index(" -c ") + 4
    script_body = preview_cmd[script_start:-3].strip('"')
    proc = subprocess.run(
        [sys.executable, "-c", script_body, sample_line],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert proc.stdout.strip() == full_preview

    # Check fzf_select_multi command flags when given 3-field items + preview_cmd + column_header + preselected_indices.
    fake_res = MagicMock(returncode=0, stdout=sample_line + "\n")
    col_hdr = format_aligned_row(["Tên môn", "Mã môn", "Loại điểm"], (44, 10, 13))
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        selected = fzf_select_multi(
            [sample_line],
            prompt="HK1 > ",
            header="Chọn môn HK1",
            column_header=col_hdr,
            preselected_indices=[1],
            tall=True,
            preview_cmd=preview_cmd,
            preview_window="down:6:wrap",
            root_dir=tmp_path,
        )
    assert selected == [sample_line]
    cmd = mock_run.call_args[0][0]
    assert "--with-nth" in cmd and cmd[cmd.index("--with-nth") + 1] == "2"
    assert "--nth" in cmd and cmd[cmd.index("--nth") + 1] == "1,2"
    assert "--preview" in cmd
    assert "--preview-window=down:6:wrap" in cmd
    from gradeflow.tui_fzf import resolve_fzf_height
    assert f"--height={resolve_fzf_height(tmp_path)}" in cmd
    assert "--min-height=22" in cmd
    # Both preselect load bind and preview scroll bind are present.
    bind_values = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "--bind"]
    assert any("load:pos(1)+select+pos(1)" in b for b in bind_values)
    assert any("alt-up:preview-up" in b and "alt-down:preview-down" in b for b in bind_values)
    # Column header sits on the very last line of --header, separated from hint bar by 1 blank line.
    header_lines = cmd[cmd.index("--header") + 1].splitlines()
    assert header_lines[-1] == col_hdr
    assert header_lines[-2] == ""
    assert "Alt+↑/↓" in header_lines[-3]


def test_curriculum_picker_displays_three_aligned_columns_header_and_full_name_preview(tmp_path: Path) -> None:
    """Menu 7 picker aligns Tên môn (44) | Mã môn (10) | Loại điểm (13) and shows full untruncated names in preview."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    long_1 = "PHỤC HỒI CHỨC NĂNG CƠ XƯƠNG KHỚP VÀ THẦN KINH LÂM SÀNG — HỌC PHẦN 1"
    long_2 = "PHỤC HỒI CHỨC NĂNG CƠ XƯƠNG KHỚP VÀ THẦN KINH LÂM SÀNG — HỌC PHẦN 2"
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "PHCN01": CourseEntry("PHCN01", long_1, long_1, credits=3.0),
            "PHCN02": CourseEntry("PHCN02", long_2, long_2, credits=3.0),
            "MILI01": CourseEntry("MILI01", "GIÁO DỤC QUỐC PHÒNG 1", "GDQP 1", score_type="pass_fail", is_gpa_counted=False),
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "PHCNK3.toml",
        ClassConfig(
            class_key="PHCNK3",
            hk1=["PHCN01"],
            hk2=[],
            input_courses=["PHCN01", "PHCN02", "MILI01"],
        ),
    )

    submenu_choices = iter(["hk1\t", "back\t"])
    captured_multi: list[dict] = []

    def fake_multi(items: list[str], **kwargs) -> list[str]:
        captured_multi.append({"items": list(items), **kwargs})
        return [items[0]]

    with (
        patch("gradeflow.cli.fzf_select_one", side_effect=lambda *_a, **_kw: next(submenu_choices)),
        patch("gradeflow.cli.fzf_select_multi", side_effect=fake_multi),
        patch("gradeflow.cli.gum_confirm", return_value=False),
    ):
        assert handle_curriculum(class_key="PHCNK3", root_dir=tmp_path) == 0

    assert len(captured_multi) == 1
    call = captured_multi[0]
    col_header = call["column_header"]
    assert call["preview_cmd"]
    assert call["preview_window"] == "down:6:wrap"

    expected_pipes = _pipe_positions(col_header)
    assert len(expected_pipes) == 2

    preview_by_code: dict[str, str] = {}
    for row in call["items"]:
        parts = row.split("\t")
        assert len(parts) == 3
        code, visible, _b64 = parts
        assert _pipe_positions(visible) == expected_pipes
        preview_by_code[code] = _decode_item_preview(row)
        if code in ("PHCN01", "PHCN02"):
            assert "…" in visible.split("│")[0]

    # Preview shows complete untruncated names so colliding prefixes remain distinguishable!
    assert long_1 in preview_by_code["PHCN01"]
    assert long_2 in preview_by_code["PHCN02"]
    assert "HỌC PHẦN 1" in preview_by_code["PHCN01"]
    assert "HỌC PHẦN 2" in preview_by_code["PHCN02"]
    assert "GIÁO DỤC QUỐC PHÒNG 1" in preview_by_code["MILI01"]


def test_courses_menu_displays_five_aligned_columns_36char_name_and_full_preview(tmp_path: Path) -> None:
    """Menu 6 course picker aligns 5 columns with 36-char name column, column_header, tall height, and full-name bottom preview."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    long_a = "KỸ THUẬT VẬT LÝ TRỊ LIỆU VÀ PHỤC HỒI CHỨC NĂNG — PHẦN LÝ THUYẾT"
    long_b = "KỸ THUẬT VẬT LÝ TRỊ LIỆU VÀ PHỤC HỒI CHỨC NĂNG — PHẦN THỰC HÀNH"
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "VLTL01": CourseEntry("VLTL01", long_a, long_a, credits=3.0),
            "VLTL02": CourseEntry("VLTL02", long_b, long_b, credits=2.0, output_alias="VLTL Thực hành"),
            "MILI01": CourseEntry("MILI01", "GIÁO DỤC QUỐC PHÒNG 1", "GDQP 1", credits=None, score_type="pass_fail", is_gpa_counted=False, pass_threshold=5.0),
        },
    )
    save_class_config(
        tmp_path / "config" / "classes" / "PHCNK3.toml",
        ClassConfig(
            class_key="PHCNK3",
            hk1=["VLTL01", "VLTL02", "MILI01"],
            hk2=[],
            input_courses=["VLTL01", "VLTL02", "MILI01"],
        ),
    )

    captured_one: list[dict] = []

    def fake_one(items: list[str], **kwargs) -> str:
        captured_one.append({"items": list(items), **kwargs})
        return items[-1]  # select 'back'

    with patch("gradeflow.cli.fzf_select_one", side_effect=fake_one):
        assert handle_courses(class_key="PHCNK3", root_dir=tmp_path) == 0

    assert len(captured_one) == 1
    call = captured_one[0]
    col_header = call["column_header"]
    assert call["tall"] is True
    assert call["preview_cmd"]
    assert call["preview_window"] == "down:6:wrap"

    expected_pipes = _pipe_positions(col_header)
    assert len(expected_pipes) == 4
    # First column width is 36 chars (+1 space before '│' => index 37).
    assert expected_pipes[0] == 37

    course_rows = [r for r in call["items"] if not r.startswith("back\t")]
    assert len(course_rows) == 3
    preview_by_code: dict[str, str] = {}
    for row in course_rows:
        parts = row.split("\t")
        assert len(parts) == 3
        code, visible, _b64 = parts
        assert _pipe_positions(visible) == expected_pipes
        assert code in visible
        preview_by_code[code] = _decode_item_preview(row)

    # Full original name visible in preview for both colliding long courses.
    assert long_a in preview_by_code["VLTL01"]
    assert long_b in preview_by_code["VLTL02"]
    assert "VLTL Thực hành" in preview_by_code["VLTL02"]
    assert "5.0" in preview_by_code["MILI01"]


def test_fzf_select_one_preserves_legacy_two_field_and_default_height(tmp_path: Path) -> None:
    """2-field items keep --with-nth 2.. and default --height=~14; tall=True enables --height=85% + --min-height=22."""
    fake_res = MagicMock(returncode=0, stdout="k\tLabel\n")
    with (
        patch("gradeflow.tui_fzf.resolve_binary_path", return_value=tmp_path / "fzf"),
        patch("gradeflow.tui_fzf.subprocess.run", return_value=fake_res) as mock_run,
    ):
        fzf_select_one(["k\tLabel"], header="Plain", root_dir=tmp_path)
        cmd_default = mock_run.call_args[0][0]
        assert "--height=~14" in cmd_default
        assert cmd_default[cmd_default.index("--with-nth") + 1] == "2.."

        fzf_select_one(["k\tLabel"], header="Tall", tall=True, root_dir=tmp_path)
        cmd_tall = mock_run.call_args[0][0]
        from gradeflow.tui_fzf import resolve_fzf_height
        assert f"--height={resolve_fzf_height(tmp_path)}" in cmd_tall
        assert "--min-height=22" in cmd_tall
