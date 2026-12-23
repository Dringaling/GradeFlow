"""Vietnamese messages for CLI argparse usage, errors, and interactive TUI."""

CLI_DESCRIPTION = "GradeFlow — Công cụ CLI tổng hợp bảng điểm học phần từ Excel vào SQLite."
CLI_USAGE_PREFIX = "Cách dùng: "
CLI_ERROR_PREFIX = "Lỗi tham số CLI: "
ARG_REQUIRED_ERROR = "Thiếu tham số bắt buộc: {missing}."
ARG_INVALID_CHOICE = "Giá trị '{value}' không hợp lệ cho {arg}. Chọn một trong: {choices}."
ARG_UNRECOGNIZED = "Không nhận diện được tham số: {args}."
MISSING_BINARY = (
    "Không tìm thấy binary '{name}' trong vendor/ lẫn PATH. "
    "Hãy chạy './install.sh' hoặc 'python3 scripts/fetch_vendor.py' để cài đặt."
)
INPUT_DIR_NOT_FOUND = "Không tìm thấy thư mục input của lớp: {path}."
NO_CLASSES_FOUND = "Chưa có thư mục lớp nào trong '{path}'."
NO_SCORE_SHEETS_FOUND = "Không tìm thấy file bảng điểm .xlsx nào trong '{path}'."
MENU_TITLE = "Chọn thao tác GradeFlow:"
MENU_ALL = "all\tChạy trọn bộ A-Z (import -> trích ĐVHT -> kiểm tra -> xuất file)"
MENU_IMPORT = "import\tNạp bảng điểm học phần vào SQLite"
MENU_EXTRACT = "extract-example\tTrích Số ĐVHT từ output_example/"
MENU_CHECK = "check\tRà soát cảnh báo & ghi đè thủ công"
MENU_EXPORT = "export\tXuất bảng điểm tổng hợp (.xlsx)"
MENU_POLICY_FMT = "policy\tChuyển đổi cách tính điểm (Hiện tại: {label})"
MENU_COURSES = "courses\tCấu hình môn học (loại điểm & ngưỡng Đạt)"
MENU_EXIT = "exit\tThoát"
POLICY_SUBMENU_HEADER = "Chuyển đổi cách tính điểm môn chưa có điểm (Hiện tại: {label}):"
POLICY_LABELS = {
    "treat_as_zero": "treat_as_zero — Tính 0đ cho môn chưa có điểm",
    "exclude_from_denom": "exclude_from_denom — Bỏ qua môn chưa có điểm (theo từng SV)",
    "exclude_class_ungraded": "exclude_class_ungraded — Chỉ bỏ qua môn khi cả lớp chưa có file điểm",
}
POLICY_PREVIEWS = {
    "treat_as_zero": (
        "Chế độ: treat_as_zero\n\n"
        "Coi các môn chưa thi, bỏ thi, hoặc lỗi thành 0đ và vẫn giữ ĐVHT\n"
        "trong mẫu số khi tính điểm tổng kết (TBC Kỳ 1, Kỳ 2, Cả năm)."
    ),
    "exclude_from_denom": (
        "Chế độ: exclude_from_denom\n\n"
        "Bỏ qua các môn chưa có điểm của từng sinh viên (loại ĐVHT môn đó\n"
        "khỏi mẫu số của riêng sinh viên chưa có điểm)."
    ),
    "exclude_class_ungraded": (
        "Chế độ: exclude_class_ungraded\n\n"
        "Bỏ qua các môn chưa có điểm NHƯNG CHỈ KHI cả lớp đều chưa có\n"
        "file bảng điểm thi của môn đó.\n"
        "Nếu môn đã có file bảng điểm trong input/ -> sinh viên thiếu điểm\n"
        "vẫn bị tính 0đ như treat_as_zero."
    ),
}
POLICY_UPDATED = "[Cấu hình] Đã chuyển cách tính điểm sang: {label}."
ALL_POLICY_NOTICE = (
    "[Cách tính điểm] Đang áp dụng chế độ: {label}.\n"
    "  (Ghi chú: muốn đổi cách tính điểm tổng, hãy chọn mục 'Chuyển đổi cách tính điểm' "
    "ở menu chính hoặc sửa ungraded_policy trong config/rules.toml.)"
)
EXPORT_MODE_VALUES = "values\tDữ liệu thuần (khuyên dùng — mở xem số ngay)"
EXPORT_MODE_FORMULA = "formula\tCông thức Excel động (=SUM, =SUMPRODUCT)"
NO_ANOMALIES = "Không có cảnh báo nào chưa xử lý cho lớp {class_key}."
EXAMPLE_DIR_MISSING = "Không tìm thấy thư mục mẫu '{path}'."
NO_EXAMPLE_FILES = "Không có file .xlsx nào trong '{path}'."

COURSES_LIST_HEADER = "Danh sách môn học lớp {class_key} (dùng chung toàn hệ thống trong courses.toml):"
COURSES_DETAIL_HEADER = "Cấu hình môn {code} — {name} (Loại: {score_type_label} | Ngưỡng Đạt: {threshold_label}):"
COURSES_SCORE_TYPE_HEADER = "Chọn loại điểm cho môn {code} — {name}:"
COURSES_BACK_TO_MAIN = "back\t← Quay lại menu chính"
COURSES_BACK_TO_LIST = "back\t← Quay lại danh sách môn học"
COURSES_BACK_TO_DETAIL = "back\t← Quay lại menu môn học"
COURSES_OPT_SCORE_TYPE_FMT = "score_type\tChuyển đổi loại điểm (Hiện tại: {label})"
COURSES_OPT_THRESHOLD_FMT = "pass_threshold\tCài đặt mức điểm coi là Đạt (Hiện tại: {label})"
COURSES_SCORE_TYPE_LABELS = {
    "numeric": "numeric — Điểm số (CÓ tính vào điểm tổng kết TBC)",
    "pass_fail": "pass_fail — Đạt/Không đạt (KHÔNG tính vào điểm tổng kết TBC)",
}
COURSES_SCORE_TYPE_PREVIEWS = {
    "numeric": (
        "Loại điểm: numeric (Điểm số)\n\n"
        "- CÓ tính vào điểm tổng kết (TBC Kỳ 1, Kỳ 2, Cả năm).\n"
        "- Hiển thị điểm số gốc ở cột chính.\n"
        "- Bắt buộc có Số ĐVHT khi xuất báo cáo."
    ),
    "pass_fail": (
        "Loại điểm: pass_fail (Đạt / Không đạt)\n\n"
        "- KHÔNG tính vào điểm tổng kết (TBC).\n"
        "- Quy đổi hiển thị Đ / KĐ dựa theo ngưỡng Đạt của môn\n"
        "  (mặc định kế thừa từ rules.toml: 4.0).\n"
        "- Giữ nguyên vị trí cột nhưng để trống ô ĐVHT hàng 5."
    ),
    "back": "Quay lại menu trước đó (tương đương nhấn phím Esc).",
}
COURSES_DETAIL_PREVIEWS = {
    "score_type": (
        "Chuyển đổi giữa hai loại điểm:\n"
        "- numeric: CÓ tính vào điểm tổng kết TBC.\n"
        "- pass_fail: KHÔNG tính vào TBC, xuất Đ/KĐ.\n\n"
        "Cấu hình lưu theo từng môn trong config/courses.toml (dùng chung mọi lớp)."
    ),
    "pass_threshold": (
        "Cài đặt ngưỡng điểm tối thiểu coi là 'Đ' (Đạt) cho môn này.\n\n"
        "- Nhập số từ 0 đến 10 (nhận cả dấu ',' hoặc '.').\n"
        "- Để trống để đặt lại về mặc định trong rules.toml (4.0).\n"
        "- Cấu hình dùng chung giữa các lớp trong config/courses.toml."
    ),
    "back": "Quay lại danh sách môn học (tương đương nhấn phím Esc).",
}
COURSES_NO_COURSES_FOUND = "Chưa tìm thấy môn học nào cho lớp '{class_key}'."
COURSES_THRESHOLD_PROMPT = "Ngưỡng Đạt 0-10 (trống = mặc định {default}): "
COURSES_THRESHOLD_INVALID = "Giá trị ngưỡng Đạt không hợp lệ ('{value}'). Chỉ nhập số từ 0 đến 10 hoặc 'default'."
COURSES_UPDATED = "[Cấu hình môn] Đã lưu {code}: loại={score_type_label}, ngưỡng Đạt={threshold_label}."
COURSES_THRESHOLD_DEFAULT_LABEL = "{value} (mặc định)"
COURSES_THRESHOLD_CUSTOM_LABEL = "{value} (riêng môn)"
