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

BATCH_SAME_CODE_DIFFERENT_NAME = (
    "Lỗi dữ liệu đầu vào: trong cùng lớp '{class_key}' có nhiều file dùng mã môn '{course_code}' "
    "nhưng tên môn khác nhau ('{first_name}' vs '{second_name}', file: {first_file}, {second_file}). "
    "Đã dừng import để bạn kiểm tra lại."
)
CATALOG_ADDED_NEW = "Đã thêm môn mới '{code}' ({name}) vào courses.toml từ input."
CATALOG_REPLACED_CODE = (
    "Đã thay thế thông tin mã môn '{code}' trong courses.toml: '{old_name}' -> '{new_name}' "
    "(đã reset credits/output_alias/pass_threshold cũ)."
)
CATALOG_REPLACED_AFFECTED_CLASSES = (
    "Lưu ý: việc thay thế mã '{code}' có thể ảnh hưởng tới các lớp đang dùng: {classes} "
    "(SQLite và file cấu hình các lớp đó được giữ nguyên)."
)
CATALOG_UNREADABLE_INPUT_WARNING = (
    "Cảnh báo: không đọc được {count} file bảng điểm trong input/ khi kiểm tra mã môn đang dùng: {files}."
)
CATALOG_CODE_CONFLICT_4A_PROMPT = (
    "Trùng mã môn '{code}': định danh mã môn phải là duy nhất!\n"
    "  - Tên cũ trong courses.toml : {old_name}\n"
    "  - Tên mới từ file input     : {new_name}\n"
    "  - Số ĐVHT môn mới           : {credits_label}\n"
    "Bạn có muốn thay thế mã cũ bằng thông tin môn mới (reset ĐVHT/output_alias/pass_threshold cũ)?"
)
CATALOG_CODE_CONFLICT_4B_PROMPT = (
    "LỖI TRÙNG MÃ MÔN '{code}': mã này đang được dùng bởi các lớp khác: {classes}!\n"
    "Định danh mã môn phải là duy nhất. Hãy kiểm tra lại đầu vào hoặc xác nhận nếu muốn thay thế:\n"
    "  - Tên cũ trong courses.toml : {old_name}\n"
    "  - Tên mới từ file input     : {new_name}\n"
    "  - Số ĐVHT môn mới           : {credits_label}\n"
    "Thay thế sẽ ảnh hưởng tới cấu hình dùng chung của toàn bộ các lớp: {classes}.\n"
    "Bạn có chắc chắn muốn thay thế mã môn cũ bằng thông tin mới không?"
)
CATALOG_CODE_CONFLICT_UNREADABLE_SUFFIX = (
    "\nCảnh báo: không đọc được các file input sau khi kiểm tra mã đang dùng (mặc định KHÔNG): {files}."
)
CATALOG_CODE_CONFLICT_ABORTED_NON_TTY = (
    "Đã dừng import do trùng mã môn '{code}' ('{old_name}' != '{new_name}') "
    "ở chế độ không tương tác (mặc định KHÔNG). Hãy kiểm tra lại đầu vào."
)
CATALOG_CREDITS_UNSET_LABEL = "Chưa có ĐVHT"
CATALOG_CREDITS_SUGGESTED_LABEL = "{credits} ĐVHT (gợi ý từ output_example: '{example_name}')"
CATALOG_CODE_CONFLICT_4A_TITLE = "TRÙNG MÃ MÔN — XÁC NHẬN THAY THẾ"
CATALOG_CODE_CONFLICT_4B_TITLE = "LỖI TRÙNG MÃ MÔN ĐANG ĐƯỢC LỚP KHÁC SỬ DỤNG"
