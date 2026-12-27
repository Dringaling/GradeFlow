"""Vietnamese messages for grade calculation and Excel export."""

MISSING_CREDITS = (
    "Môn tính TBC '{course_code}' chưa có Số ĐVHT hợp lệ (hiện tại: {credits}). "
    "Hãy cập nhật config/courses.toml hoặc [credit_overrides] trong config/classes/{class_key}.toml."
)
UNCONFIGURED_COURSE_MISSING_CREDITS = (
    "Môn '{course_code}' chưa có trong config/courses.toml (chưa xuất hiện trong file điểm input) "
    "và chưa có Số ĐVHT ở [credit_overrides] trong config/classes/{class_key}.toml nên chưa hợp lệ để tính điểm."
)
TEMPLATE_NOT_FOUND = "Không tìm thấy file template xuất báo cáo tại: {path}."
OUTPUT_WRITE_FAILED = (
    "Không thể ghi file output '{path}' (có thể file đang được mở hoặc thiếu quyền ghi): {detail}."
)
LIBREOFFICE_NOT_FOUND = (
    "Cảnh báo: Không tìm thấy LibreOffice (soffice) để tính lại giá trị lưu đệm cho chế độ formula. "
    "File vẫn được xuất đầy đủ công thức Excel."
)
LIBREOFFICE_RECALC_FAILED = (
    "Cảnh báo: LibreOffice tính lại công thức không thành công ({detail}). "
    "File vẫn được xuất đầy đủ công thức Excel."
)
SPECIAL_K_EXCLUDED_WARNING = (
    "SV {student_id} chỉ có trạng thái '{code}' ở môn {course_code} (tạm để trống theo exclude_flag)."
)
EXPORT_SUMMARY = (
    "Đã xuất bảng điểm '{path}': {student_count} sinh viên, "
    "ĐVHT HK1={hk1_credits}, HK2={hk2_credits}, Cả năm={year_credits}, chế độ={mode}, "
    "{anomaly_count} cảnh báo."
)
