"""Vietnamese messages for the import pipeline and conflict resolution."""

DUPLICATE_IDENTICAL_RECORD = (
    "Bản ghi trùng hệt giữa các file cho SV {student_id}, môn {course_code}, lần {attempt_no} "
    "(điểm/trạng thái={display_value}, ngày thi={exam_date})."
)
CONFLICT_REGRADE = (
    "Nghi vấn phúc khảo/cập nhật: SV {student_id} ({full_name}), môn {course_code}, lần {attempt_no}: "
    "cũ={old_value} -> mới={new_value}."
)
CONFLICT_DIFFERENT_SESSION = (
    "Khác đợt thi nhưng cùng lần thi {attempt_no}: SV {student_id} ({full_name}), môn {course_code}: "
    "cũ ({old_date}: {old_value}) -> mới ({new_date}: {new_value})."
)
IMPORT_SUMMARY = (
    "Hoàn tất nạp dữ liệu lớp {class_key}: {files_imported} file mới, "
    "{files_skipped} file trùng SHA-256 bị bỏ qua, {records_inserted} bản ghi mới, "
    "{records_deactivated} bản ghi cũ được thay thế, {anomalies_logged} cảnh báo."
)
INVALID_RESOLUTION_ACTION = "Hành động xử lý xung đột không hợp lệ: '{action}'."
