"""Vietnamese messages for configuration loading, validation, and writing."""

CONFIG_FILE_NOT_FOUND = "Không tìm thấy file cấu hình: {path}. Hãy kiểm tra lại đường dẫn trong dự án."
TOML_SYNTAX_ERROR = "File cấu hình TOML bị sai cú pháp tại {path} (dòng {line}, cột {col}): {detail}."
DOUBLE_BRACE_PATTERN_ERROR = (
    "Mẫu đường dẫn '{key}' tại {path} đang dùng ngoặc nhọn kép '{value}'. "
    "Hãy sửa thành ngoặc nhọn đơn (ví dụ: '{{class_key}}')."
)
MISSING_CLASS_KEY = "Thiếu khóa bắt buộc [meta].class_key trong file cấu hình lớp: {path}."
INVALID_SCORE_TYPE = "Giá trị score_type không hợp lệ ('{value}') cho môn '{course_code}' trong {path}."
INVALID_UNGRADED_POLICY = (
    "Giá trị gpa.ungraded_policy không hợp lệ ('{value}') trong {path}. "
    "Chỉ hỗ trợ 'treat_as_zero', 'exclude_from_denom' hoặc 'exclude_class_ungraded'."
)
INVALID_VALUE_MODE = (
    "Giá trị output.value_mode không hợp lệ ('{value}') trong {path}. "
    "Chỉ hỗ trợ 'values' hoặc 'formula'."
)
INVALID_FORMAT_PATTERN = (
    "Mẫu '{key}' không hợp lệ ('{value}') trong {path}: {detail}."
)
INVALID_PASS_THRESHOLD = (
    "Giá trị pass_threshold không hợp lệ ('{value}') cho môn '{course_code}' trong {path}. "
    "Chỉ chấp nhận số trong khoảng từ 0 đến 10."
)
INVALID_CREDITS = (
    "Giá trị Số ĐVHT (credits) không hợp lệ ('{value}') cho môn '{course_code}' trong {path}. "
    "Chỉ chấp nhận số dương lớn hơn 0."
)
COURSE_NOT_FOUND_IN_CATALOG = (
    "Không tìm thấy mã môn '{course_code}' trong {path}."
)
