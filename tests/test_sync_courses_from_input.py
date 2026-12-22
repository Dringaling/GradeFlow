"""Regression tests for syncing courses.toml from authoritative input score sheets."""

from pathlib import Path

from gradeflow.config import CourseEntry, load_courses_catalog, save_courses_catalog
from gradeflow.importer import sync_courses_catalog_from_sheets
from gradeflow.parsers.score_sheet import parse_score_sheet
from tests.fixtures.score_sheet_factory import create_numeric_score_sheet


def test_sync_courses_updates_mismatched_official_name_and_adds_new_course(tmp_path: Path) -> None:
    """Authoritative input score sheets update mismatched names and append new course codes."""
    catalog_path = tmp_path / "courses.toml"
    save_courses_catalog(
        catalog_path,
        {
            "PHYL00": CourseEntry(
                course_code="PHYL00",
                official_name="SINH LÝ HỌC",
                display_name="Sinh lý học",
                aliases=["Sinh lý học"],
                credits=3.0,
                score_type="numeric",
                is_gpa_counted=True,
            ),
        },
    )

    s1 = parse_score_sheet(
        create_numeric_score_sheet(
            tmp_path / "PHYL00.xlsx",
            course_title="TRIẾT HỌC MÁC - LÊ NIN",
            object_code="PHYL00.2627.XNTHK3.HATHK1.LT",
        )
    )
    s2 = parse_score_sheet(
        create_numeric_score_sheet(
            tmp_path / "NEW01.xlsx",
            course_title="HÓA HỌC ĐẠI CƯƠNG",
            object_code="NEW01.2627.XNTHK3",
        )
    )

    updated_catalog, changes = sync_courses_catalog_from_sheets(catalog_path, [s1, s2])
    assert len(changes) == 2
    assert updated_catalog["PHYL00"].official_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert updated_catalog["PHYL00"].display_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert "TRIẾT HỌC MÁC - LÊ NIN" in updated_catalog["PHYL00"].aliases
    assert updated_catalog["PHYL00"].credits == 3.0  # preserve existing credits!
    assert "NEW01" in updated_catalog
    assert updated_catalog["NEW01"].official_name == "HÓA HỌC ĐẠI CƯƠNG"

    # Verify changes were persisted to disk.
    reloaded = load_courses_catalog(catalog_path)
    assert reloaded["PHYL00"].official_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert "NEW01" in reloaded
