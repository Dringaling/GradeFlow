"""Tests for release.sh uv lock --check and auto-creating missing config/classes/<class_key>.toml."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tomllib

from openpyxl import Workbook
import pytest

from gradeflow.cli import handle_export, handle_import
from gradeflow.config import (
    ClassConfig,
    CourseEntry,
    load_class_config,
    save_class_config,
    save_courses_catalog,
)
from gradeflow.db import (
    connect_database,
    initialize_schema,
    insert_exam_record,
    insert_import_batch,
    upsert_course,
    upsert_student,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_score_sheet(path: Path, *, object_code: str, official_name: str, pass_fail: bool = False) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.append([f"KẾT QUẢ THI HỌC PHẦN: {official_name}"])
    ws.append([f"ĐỐI TƯỢNG: {object_code}"])
    ws.append(["LẦN THI: 1"])
    ws.append(["NGÀY THI: 10/01/2026"])
    if pass_fail:
        ws.append(["MÃ SV", "Họ và tên", "XẾP LOẠI"])
        ws.append(["SV01", "Nguyễn Văn A", "Đ"])
    else:
        ws.append(["MÃ SV", "Họ và tên", "ĐIỂM HP"])
        ws.append(["SV01", "Nguyễn Văn A", 8.0])
    wb.save(path)
    wb.close()
    return path


def test_release_sh_runs_test_before_bumping_and_committing_version(tmp_path: Path) -> None:
    """release.sh runs make test FIRST, then bumps pyproject.toml/uv.lock, commits, and tags."""
    fake_repo = tmp_path / "repo"
    (fake_repo / "scripts").mkdir(parents=True)
    release_script = fake_repo / "scripts" / "release.sh"
    release_script.write_text((REPO_ROOT / "scripts" / "release.sh").read_text(encoding="utf-8"), encoding="utf-8")
    release_script.chmod(0o755)
    pyproject_path = fake_repo / "pyproject.toml"
    pyproject_path.write_text('[project]\nname = "gradeflow"\nversion = "0.1.0"\n', encoding="utf-8")
    next_ver = "0.1.1"
    next_tag = "v0.1.1"

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True)
    log_file = tmp_path / "release.log"

    git_stub = fake_bin / "git"
    git_stub.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
if [ "$1" = "status" ]; then exit 0; fi
if [ "$1" = "rev-parse" ]; then exit 1; fi
printf 'git %s\\n' "$*" >> '{log_file}'
""",
        encoding="utf-8",
    )
    git_stub.chmod(0o755)

    uv_stub = fake_bin / "uv"
    uv_stub.write_text(
        f"""#!/usr/bin/env bash
printf 'uv %s\\n' "$*" >> '{log_file}'
if [ "$1" = "lock" ] && [ "${{2:-}}" = "--check" ]; then exit 1; fi
exit 0
""",
        encoding="utf-8",
    )
    uv_stub.chmod(0o755)

    make_stub = fake_bin / "make"
    make_stub.write_text(
        f"#!/usr/bin/env bash\nprintf 'make %s\\n' \"$*\" >> '{log_file}'\nexit 0\n",
        encoding="utf-8",
    )
    make_stub.chmod(0o755)

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res = subprocess.run(
        ["bash", str(release_script), next_tag],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr
    assert tomllib.loads(pyproject_path.read_text(encoding="utf-8"))["project"]["version"] == next_ver

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert "uv lock --check" in lines
    assert "uv lock" in lines
    assert "git add pyproject.toml uv.lock" in lines
    expected_commit = f"git commit -m chores: bump release version {next_ver}"
    assert expected_commit in lines
    assert lines.index("make test") < lines.index("uv lock --check")
    assert lines.index("make test") < lines.index(expected_commit)
    assert lines.index(expected_commit) < lines.index(f"git tag -a {next_tag} -m Release {next_tag}")


def test_release_sh_does_not_bump_or_commit_when_tests_fail(tmp_path: Path) -> None:
    """When make test fails, release.sh aborts without mutating pyproject.toml, committing, or tagging."""
    fake_repo = tmp_path / "repo"
    (fake_repo / "scripts").mkdir(parents=True)
    release_script = fake_repo / "scripts" / "release.sh"
    release_script.write_text((REPO_ROOT / "scripts" / "release.sh").read_text(encoding="utf-8"), encoding="utf-8")
    release_script.chmod(0o755)
    pyproject_path = fake_repo / "pyproject.toml"
    pyproject_path.write_text('[project]\nname = "gradeflow"\nversion = "0.1.0"\n', encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(parents=True)
    log_file = tmp_path / "release.log"

    git_stub = fake_bin / "git"
    git_stub.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
if [ "$1" = "status" ]; then exit 0; fi
if [ "$1" = "rev-parse" ]; then exit 1; fi
printf 'git %s\\n' "$*" >> '{log_file}'
""",
        encoding="utf-8",
    )
    git_stub.chmod(0o755)

    make_stub = fake_bin / "make"
    make_stub.write_text(
        f"#!/usr/bin/env bash\nprintf 'make %s\\n' \"$*\" >> '{log_file}'\nexit 1\n",
        encoding="utf-8",
    )
    make_stub.chmod(0o755)

    env = {**os.environ, "PATH": f"{fake_bin}:{os.environ['PATH']}"}
    res = subprocess.run(
        ["bash", str(release_script), "v0.1.1"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    # pyproject.toml must remain untouched at 0.1.0 and no commit/tag may be created.
    assert tomllib.loads(pyproject_path.read_text(encoding="utf-8"))["project"]["version"] == "0.1.0"
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert lines == ["make test"]


def test_handle_import_auto_creates_missing_class_config_and_preserves_existing(tmp_path: Path) -> None:
    """handle_import creates config/classes/<class_key>.toml when absent, never overwriting existing."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(tmp_path / "config" / "courses.toml", {})

    class_input = tmp_path / "input" / "NEWCLS"
    class_input.mkdir(parents=True)
    _write_score_sheet(class_input / "num.xlsx", object_code="NUM01.2627.NEWCLS", official_name="Môn Số")
    _write_score_sheet(class_input / "pf.xlsx", object_code="PF01.2627.NEWCLS", official_name="GDTC", pass_fail=True)

    rc = handle_import(class_key="NEWCLS", root_dir=tmp_path)
    assert rc == 0

    class_cfg_path = tmp_path / "config" / "classes" / "NEWCLS.toml"
    assert class_cfg_path.is_file()
    cfg = load_class_config(class_cfg_path)
    assert cfg.class_key == "NEWCLS"
    assert cfg.hk1 == ["NUM01", "PF01"]
    assert cfg.hk2 == []

    # Existing config must never be overwritten.
    custom = ClassConfig(class_key="NEWCLS", display_title="Custom Title", hk1=["CUSTOM"], hk2=[])
    save_class_config(class_cfg_path, custom)
    rc2 = handle_import(class_key="NEWCLS", root_dir=tmp_path)
    assert rc2 == 0
    reloaded = load_class_config(class_cfg_path)
    assert reloaded.display_title == "Custom Title"
    # input_courses syncs to actual input/ files and prunes stale 'CUSTOM' from hk1.
    assert reloaded.input_courses == ["NUM01", "PF01"]
    assert reloaded.hk1 == []


def test_handle_export_auto_creates_missing_class_config_from_db(tmp_path: Path) -> None:
    """If a class DB already exists without config/classes/<class_key>.toml, export auto-generates it."""
    (tmp_path / "config" / "classes").mkdir(parents=True)
    (tmp_path / "templates").mkdir(parents=True)
    (tmp_path / "templates" / "output_template.xlsx").write_bytes(
        (REPO_ROOT / "templates" / "output_template.xlsx").read_bytes()
    )
    (tmp_path / "config" / "rules.toml").write_text(
        (REPO_ROOT / "config" / "rules.example.toml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    save_courses_catalog(
        tmp_path / "config" / "courses.toml",
        {
            "MON_A": CourseEntry("MON_A", "Môn A", "Môn A", credits=2.0, score_type="numeric", is_gpa_counted=True),
        },
    )
    conn = connect_database(tmp_path / "data" / "NEWCLS" / "grades.db")
    initialize_schema(conn)
    upsert_course(conn, course_code="MON_A", official_name="Môn A", display_name="Môn A", credits=2.0, score_type="numeric", is_gpa_counted=True)
    upsert_student(conn, student_id="SV01", full_name="Nguyễn Văn A", dob="01/01/2004", group_no="1", class_label="L1", cohort="K3")
    b1 = insert_import_batch(conn, class_key="NEWCLS", file_role="score_sheet", file_name="a.xlsx", file_sha256="s1", course_code="MON_A", attempt_no=1)
    insert_exam_record(conn, batch_id=b1, class_key="NEWCLS", student_id="SV01", course_code="MON_A", attempt_no=1, exam_date="2026-01-10", score_hp=8.0, status="passed")
    conn.commit()
    conn.close()

    out_path = handle_export(class_key="NEWCLS", root_dir=tmp_path)
    assert out_path.is_file()
    class_cfg_path = tmp_path / "config" / "classes" / "NEWCLS.toml"
    assert class_cfg_path.is_file()
    assert load_class_config(class_cfg_path).hk1 == ["MON_A"]
