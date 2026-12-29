"""Regression tests for syncing courses.toml from authoritative input score sheets."""

from pathlib import Path

import pytest

from gradeflow.config import CourseEntry, load_courses_catalog, save_courses_catalog
from gradeflow.errors import UserCancelledError
from gradeflow.importer import CourseCodeConflict, sync_courses_catalog_from_sheets
from gradeflow.parsers.score_sheet import parse_score_sheet
from tests.fixtures.score_sheet_factory import create_numeric_score_sheet


def test_sync_courses_requires_confirm_on_mismatched_official_name_and_resets_metadata(
    tmp_path: Path,
) -> None:
    """Mismatched official_name on same course_code requires confirmation; confirming replaces and resets metadata."""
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
                pass_threshold=5.0,
                output_alias="Sinh lý",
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

    # Declining replacement aborts cleanly without touching courses.toml.
    with pytest.raises(UserCancelledError):
        sync_courses_catalog_from_sheets(
            catalog_path,
            [s1, s2],
            conflict_resolver=lambda _conflict: False,
        )
    assert load_courses_catalog(catalog_path)["PHYL00"].official_name == "SINH LÝ HỌC"
    assert "NEW01" not in load_courses_catalog(catalog_path)

    seen_conflicts: list[CourseCodeConflict] = []

    def _accept(conflict: CourseCodeConflict) -> bool:
        seen_conflicts.append(conflict)
        return True

    updated_catalog, changes = sync_courses_catalog_from_sheets(
        catalog_path,
        [s1, s2],
        conflict_resolver=_accept,
    )
    assert len(seen_conflicts) == 1
    assert seen_conflicts[0].default_confirm is True
    assert len(changes) == 2
    assert updated_catalog["PHYL00"].official_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert updated_catalog["PHYL00"].display_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert updated_catalog["PHYL00"].aliases == ["TRIẾT HỌC MÁC - LÊ NIN"]
    assert updated_catalog["PHYL00"].credits is None
    assert updated_catalog["PHYL00"].pass_threshold is None
    assert updated_catalog["PHYL00"].output_alias is None
    assert "NEW01" in updated_catalog
    assert updated_catalog["NEW01"].official_name == "HÓA HỌC ĐẠI CƯƠNG"

    # Verify changes were persisted to disk.
    reloaded = load_courses_catalog(catalog_path)
    assert reloaded["PHYL00"].official_name == "TRIẾT HỌC MÁC - LÊ NIN"
    assert "NEW01" in reloaded
