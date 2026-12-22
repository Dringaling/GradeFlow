"""Synthetic workbook factories for anonymized parser and pipeline tests."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook


def create_numeric_score_sheet(
    file_path: Path,
    *,
    course_title: str = "SINH HỌC VÀ DI TRUYỀN",
    object_code: str = "GENB03.2627.XNTHK3.TH.T81T82",
    attempt_no: int = 1,
    exam_date: str = "24/10/2026",
    include_components: bool = False,
    rows: list[tuple[object, ...]] | None = None,
    system_calc_at: str = "25/10/2026 08:30",
    exported_at: str = "26/10/2026 09:00",
) -> Path:
    """Create a synthetic numeric score sheet (.xlsx) mimicking school export layout."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "BangDiem"

    sheet.append([f"KẾT QUẢ THI HỌC PHẦN: {course_title}"])
    sheet.append([f"ĐỐI TƯỢNG: {object_code}"])
    sheet.append([f"LẦN THI: {attempt_no}"])
    sheet.append([f"NGÀY THI: {exam_date}"])
    sheet.append([])

    if include_components:
        sheet.append(
            ["STT", "MÃ SV", "HỌ VÀ TÊN", "CUỐI KỲ (75%)", "THỰC HÀNH (25%)", "ĐIỂM HP", "ĐIỂM HP (BẬC)", "GHI CHÚ"]
        )
        default_rows: list[tuple[object, ...]] = [
            (1, "SV001", "Nguyễn Văn An", "6.0", "8.0", "6.5", "C", ""),
        ]
    else:
        sheet.append(["STT", "MÃ SV", "HỌ VÀ TÊN", "ĐIỂM HP", "ĐIỂM HP (BẬC)", "GHI CHÚ"])
        default_rows = [
            (1, "SV001", "Nguyễn Văn An", "6.7", "C", ""),
        ]

    for row in rows if rows is not None else default_rows:
        sheet.append(list(row))

    sheet.append([])
    sheet.append([])
    sheet.append([f"Thông tin ngày giờ bảng điểm: {system_calc_at}"])
    sheet.append([f"Thông tin ngày giờ xuất: {exported_at}"])

    file_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(file_path)
    return file_path


def create_pass_fail_score_sheet(
    file_path: Path,
    *,
    course_title: str = "GIÁO DỤC THỂ CHẤT I,II",
    object_code: str = "GDTC12.2627.XNTHK3",
    attempt_no: int = 1,
    exam_date: str = "10/11/2026",
    rows: list[tuple[object, ...]] | None = None,
) -> Path:
    """Create a synthetic pass/fail score sheet using XẾP LOẠI (Đ/KĐ)."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "BangDiem"

    sheet.append([f"KẾT QUẢ THI HỌC PHẦN: {course_title}"])
    sheet.append([f"ĐỐI TƯỢNG: {object_code}"])
    sheet.append([f"LẦN THI: {attempt_no}"])
    sheet.append([f"NGÀY THI: {exam_date}"])
    sheet.append([])
    sheet.append(["STT", "MÃ SV", "HỌ VÀ TÊN", "XẾP LOẠI", "GHI CHÚ"])

    default_rows: list[tuple[object, ...]] = [
        (1, "SV001", "Nguyễn Văn An", "Đ", ""),
        (2, "SV002", "Trần Thị Bình", "KĐ", ""),
    ]
    for row in rows if rows is not None else default_rows:
        sheet.append(list(row))

    file_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(file_path)
    return file_path
