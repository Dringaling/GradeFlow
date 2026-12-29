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
FZF_HINT_WITH_PREVIEW = "↑/↓: chọn lệnh • Enter: thực hiện • Alt+↑/↓: đọc mô tả • Esc: quay lại"
FZF_HINT_BASIC = "↑/↓: chọn lệnh • Enter: thực hiện • Esc: quay lại"
FZF_HINT_MULTI = "Tab: chọn/hủy chọn (lưu đúng thứ tự chọn) • ↑/↓: di chuyển • Enter: lưu kết quả • Esc: hủy (không lưu)"
FZF_HINT_MULTI_WITH_PREVIEW = (
    "Tab: chọn/hủy chọn (lưu đúng thứ tự chọn) • ↑/↓: di chuyển • Alt+↑/↓: đọc mô tả • Enter: lưu • Esc: hủy"
)
COURSE_TYPE_SHORT_NUMERIC = "Điểm số (TBC)"
COURSE_TYPE_SHORT_PASS_FAIL = "Đạt/KĐ"
CURRICULUM_TABLE_HEADERS = ("Tên môn", "Mã môn", "Loại điểm")
COURSES_TABLE_HEADERS = ("Tên môn", "Mã môn", "Loại điểm", "ĐVHT", "Ngưỡng Đạt")
COURSES_BACK_PREVIEW = "Quay lại menu chính (tương đương nhấn phím Esc)."
MENU_TITLE = "Chọn thao tác GradeFlow:"
MENU_ALL = "all\t[A-Z] Chạy trọn bộ (import → trích ĐVHT → kiểm tra → xuất file)"
MENU_IMPORT = "import\t1. Nạp bảng điểm học phần vào SQLite"
MENU_EXTRACT = "extract-example\t2. Trích Số ĐVHT từ thư mục output_example/"
MENU_CHECK = "check\t3. Rà soát cảnh báo & ghi đè thủ công"
MENU_EXPORT = "export\t4. Xuất bảng điểm tổng hợp (.xlsx)"
MENU_POLICY_FMT = "policy\t5. Chuyển đổi cách tính điểm (Hiện tại: {label})"
MENU_COURSES = "courses\t6. Cấu hình môn học (loại điểm & ngưỡng Đạt)"
MENU_CURRICULUM = "curriculum\t7. Cấu hình môn học theo học kỳ (HK1 / HK2)"
MENU_EXIT = "exit\tThoát"
MENU_PREVIEWS = {
    "all": (
        "[A-Z] Chạy trọn bộ\n\n"
        "Mục đích:\n"
        "  Xóa DB cũ của lớp rồi chạy liên tiếp 4 bước:\n"
        "  1. Nạp bảng điểm → 2. Trích ĐVHT (nếu có) → 3. Kiểm tra → 4. Xuất Excel.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi bạn đã chép đủ file bảng điểm vào input/ và muốn ra file tổng hợp ngay.\n\n"
        "Ví dụ:\n"
        "  Có file điểm mônA (MONA) của sinh_viên_A (MSV_A) trong input/LOP1/.\n"
        "  Chọn [A-Z] → nhận ngay file Excel tổng hợp LOP1_YYYYMMDD_01.xlsx."
    ),
    "import": (
        "1. Nạp bảng điểm học phần vào SQLite\n\n"
        "Mục đích:\n"
        "  Đọc tất cả file .xlsx trong input/<lớp>/, tự tạo cấu hình lớp nếu thiếu,\n"
        "  và lưu lịch sử điểm gốc vào SQLite.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi vừa thêm file bảng điểm mới hoặc muốn cập nhật điểm thi lại.\n\n"
        "Ví dụ:\n"
        "  sinh_viên_A (MSV_A) có điểm mônA (MONA) lần 1 là 4.5, lần 2 là 6.5.\n"
        "  Hệ thống lưu riêng cả 2 lần thi thay vì ghi đè mất lịch sử."
    ),
    "extract-example": (
        "2. Trích Số ĐVHT từ thư mục output_example/\n\n"
        "Mục đích:\n"
        "  Đọc file bảng điểm mẫu để lấy Số ĐVHT của từng môn và báo nếu lệch\n"
        "  so với config/courses.toml.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi có file bảng điểm tổng hợp mẫu và muốn kiểm tra/cập nhật nhanh ĐVHT.\n\n"
        "Ví dụ:\n"
        "  File mẫu ghi mônA (MONA) có 3 ĐVHT nhưng courses.toml đang trống.\n"
        "  Chạy bước này sẽ gợi ý cập nhật MONA = 3 vào courses.toml."
    ),
    "check": (
        "3. Rà soát cảnh báo & ghi đè thủ công\n\n"
        "Mục đích:\n"
        "  Hiển thị các cảnh báo chưa xử lý (lệch công thức, thiếu điểm, trùng lần thi)\n"
        "  và cho phép ghi đè thủ công (vd: nhập 'K').\n\n"
        "Khi nào nên dùng:\n"
        "  Sau khi nạp bảng điểm (bước 1) để kiểm tra dữ liệu trước khi xuất file.\n\n"
        "Ví dụ:\n"
        "  sinh_viên_A (MSV_A) bị vắng thi mônA (MONA) cần ghi 'K' thủ công.\n"
        "  Dùng mục này để lưu ghi đè mà không sửa file điểm gốc."
    ),
    "export": (
        "4. Xuất bảng điểm tổng hợp (.xlsx)\n\n"
        "Mục đích:\n"
        "  Tổng hợp điểm từ SQLite theo cấu hình hiện tại (cách tính điểm, loại môn,\n"
        "  ngưỡng Đạt) và xuất ra file Excel trong output/.\n\n"
        "Khi nào nên dùng:\n"
        "  Sau khi đã nạp điểm xong, hoặc sau khi vừa đổi cấu hình ở mục 5 hoặc 6.\n\n"
        "Ví dụ:\n"
        "  Vừa đổi mônA (MONA) từ numeric sang pass_fail ở mục 6.\n"
        "  Chỉ cần chạy lại bước 4 để xuất Excel mới (không cần nạp lại)."
    ),
    "policy": (
        "5. Chuyển đổi cách tính điểm (môn chưa có điểm)\n\n"
        "Mục đích:\n"
        "  Chọn cách xử lý mẫu số ĐVHT khi sinh viên hoặc cả lớp chưa có điểm\n"
        "  (lưu chung trong config/rules.toml).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi cần chuyển giữa tính 0đ, bỏ qua theo từng sinh viên, hoặc chỉ bỏ qua\n"
        "  môn khi cả lớp chưa có file bảng điểm.\n\n"
        "Ví dụ:\n"
        "  mônA (MONA, 2 ĐVHT) chưa có điểm của sinh_viên_A (MSV_A).\n"
        "  Chọn treat_as_zero thì tính 0đ; chọn exclude_from_denom thì bỏ 2 ĐVHT."
    ),
    "courses": (
        "6. Cấu hình môn học (loại điểm & ngưỡng Đạt)\n\n"
        "Mục đích:\n"
        "  Đổi từng môn giữa điểm số (numeric, tính TBC) và Đạt/Không đạt (pass_fail,\n"
        "  không tính TBC), đồng thời đặt ngưỡng điểm Đạt, Số ĐVHT và tên báo cáo đầu ra.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi có môn chỉ xét Đ/KĐ, cần nhập ĐVHT, hoặc đổi tên ngắn gọn khi xuất Excel.\n\n"
        "Ví dụ:\n"
        "  mônA (MONA) đặt pass_fail và ngưỡng Đạt = 5.0.\n"
        "  sinh_viên_A (MSV_A) được 4.5 -> KĐ; thi lại 6.0 -> Đ (lịch sử: 'KĐ; Đ')."
    ),
    "curriculum": (
        "7. Cấu hình môn học theo học kỳ (HK1 / HK2)\n\n"
        "Mục đích:\n"
        "  Chọn danh sách môn và sắp xếp đúng thứ tự cột xuất ra cho Học kỳ 1 và\n"
        "  Học kỳ 2 của riêng từng lớp (lưu trong config/classes/<lớp>.toml).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi cần chuyển môn giữa HK1 và HK2, hoặc sắp xếp lại thứ tự các cột môn\n"
        "  trên file Excel tổng hợp theo đúng khung chương trình của lớp.\n\n"
        "Ví dụ:\n"
        "  Chọn mônA (MONA) vào HK1 trước rồi chọn mônB -> file xuất đặt cột MONA\n"
        "  trước mônB và tự tách môn pass_fail sang nhóm không tính TBC của đúng kỳ đó."
    ),
    "exit": "",
}
POLICY_SUBMENU_HEADER = "Chuyển đổi cách tính điểm môn chưa có điểm (Hiện tại: {label}):"
POLICY_LABELS = {
    "treat_as_zero": "treat_as_zero — Tính 0đ cho môn chưa có điểm",
    "exclude_from_denom": "exclude_from_denom — Bỏ qua môn chưa có điểm (theo từng SV)",
    "exclude_class_ungraded": "exclude_class_ungraded — Chỉ bỏ qua môn khi cả lớp chưa có file điểm",
}
POLICY_PREVIEWS = {
    "treat_as_zero": (
        "Chế độ: treat_as_zero\n\n"
        "Mục đích:\n"
        "  Coi mọi môn chưa có điểm là 0đ và vẫn giữ nguyên ĐVHT trong mẫu số TBC.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi bảng điểm đã đầy đủ và sinh viên thiếu điểm bị tính 0đ.\n\n"
        "Ví dụ:\n"
        "  sinh_viên_A (MSV_A) có MONA (2 ĐVHT) = 8.0, MONB (3 ĐVHT) chưa thi.\n"
        "  TBC = (8.0 × 2 + 0 × 3) / (2 + 3) = 3.2."
    ),
    "exclude_from_denom": (
        "Chế độ: exclude_from_denom\n\n"
        "Mục đích:\n"
        "  Bỏ qua môn chưa có điểm của từng sinh viên (loại ĐVHT môn đó khỏi mẫu số).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi đang tổng hợp giữa kỳ hoặc sinh viên được hoãn thi hợp lệ.\n\n"
        "Ví dụ:\n"
        "  sinh_viên_A (MSV_A) có MONA (2 ĐVHT) = 8.0, mônB chưa có điểm.\n"
        "  TBC = (8.0 × 2) / 2 = 8.0."
    ),
    "exclude_class_ungraded": (
        "Chế độ: exclude_class_ungraded\n\n"
        "Mục đích:\n"
        "  Chỉ bỏ qua môn khi CẢ LỚP đều chưa có file điểm của môn đó.\n"
        "  Nếu môn đã có file điểm -> SV thiếu điểm vẫn bị tính 0đ.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi mới nộp bảng điểm một số môn và muốn tính chính xác các môn đã thi.\n\n"
        "Ví dụ:\n"
        "  Cả lớp đã thi mônA (MONA, 2 ĐVHT) nhưng chưa có file mônB.\n"
        "  sinh_viên_A (MSV_A) thiếu điểm MONA -> vẫn tính 0đ cho MONA; MONB được bỏ qua."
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
EXPORT_MODE_PREVIEWS = {
    "values": (
        "Chế độ xuất: values (Dữ liệu thuần)\n\n"
        "Mục đích:\n"
        "  Ghi sẵn kết quả ĐVHT tổng và điểm TBC đã tính chính xác bằng Decimal.\n\n"
        "Khi nào nên dùng:\n"
        "  Khuyên dùng khi gửi bảng điểm chính thức hoặc mở xem ngay không cần Excel.\n\n"
        "Ví dụ:\n"
        "  Ô TBC của sinh_viên_A (MSV_A) với mônA (MONA) hiện thẳng số 8.0."
    ),
    "formula": (
        "Chế độ xuất: formula (Công thức Excel)\n\n"
        "Mục đích:\n"
        "  Ghi công thức Excel động (=SUM, =SUMPRODUCT/...) để tự tính lại khi sửa.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi bạn muốn mở Excel chỉnh thử điểm mônA (MONA) và xem TBC tự đổi.\n\n"
        "Ví dụ:\n"
        "  Ô TBC của sinh_viên_A (MSV_A) chứa =IFERROR(SUMPRODUCT(...)/..., \"\")."
    ),
}
NO_ANOMALIES = "Không có cảnh báo nào chưa xử lý cho lớp {class_key}."
EXAMPLE_DIR_MISSING = "Không tìm thấy thư mục mẫu '{path}'."
NO_EXAMPLE_FILES = "Không có file .xlsx nào trong '{path}'."
EXAMPLE_SKIPPED_NOTICE_TITLE = "BỎ QUA FILE BÁO CÁO MẪU — DÙNG MẪU SẴN CÓ CỦA HỆ THỐNG"
EXAMPLE_SKIPPED_NOTICE_LINES = (
    "Đã bỏ qua file báo cáo mẫu '{file_name}' do lỗi cấu trúc so với template.",
    "Lý do: {reason}",
    "Hệ thống sẽ tiếp tục xuất báo cáo bằng file mẫu sẵn có của hệ thống ({template_name}).",
)

COURSES_LIST_HEADER = "Danh sách môn học lớp {class_key} (dùng chung toàn hệ thống trong courses.toml):"
COURSES_DETAIL_HEADER = (
    "Cấu hình môn {code} — {name} (Dùng chung toàn hệ thống trong courses.toml | "
    "Loại: {score_type_label} | Ngưỡng Đạt: {threshold_label}):"
)
COURSES_SCORE_TYPE_HEADER = "Chọn loại điểm cho môn {code} — {name}:"
COURSES_BACK_TO_MAIN = "back\t← Quay lại menu chính"
COURSES_BACK_TO_LIST = "back\t← Quay lại danh sách môn học"
COURSES_BACK_TO_DETAIL = "back\t← Quay lại menu môn học"
COURSES_OPT_SCORE_TYPE_FMT = "score_type\tChuyển đổi loại điểm (Hiện tại: {label})"
COURSES_OPT_THRESHOLD_FMT = "pass_threshold\tCài đặt mức điểm coi là Đạt (Hiện tại: {label})"
COURSES_OPT_CREDITS_FMT = "credits\tCài đặt Số ĐVHT (tín chỉ) (Hiện tại: {label})"
COURSES_OPT_OUTPUT_ALIAS_FMT = "output_alias\tSửa tên môn trên báo cáo đầu ra (Hiện tại: {label})"
COURSES_SCORE_TYPE_LABELS = {
    "numeric": "numeric — Điểm số (CÓ tính vào điểm tổng kết TBC)",
    "pass_fail": "pass_fail — Đạt/Không đạt (KHÔNG tính vào điểm tổng kết TBC)",
}
COURSES_SCORE_TYPE_PREVIEWS = {
    "numeric": (
        "Loại điểm: numeric (Điểm số)\n\n"
        "Mục đích:\n"
        "  Ghi nhận môn bằng điểm số và CÓ tính vào điểm tổng kết TBC.\n\n"
        "Khi nào nên dùng:\n"
        "  Dùng cho các môn tính tín chỉ/ĐVHT bình thường.\n\n"
        "Ví dụ:\n"
        "  mônA (MONA, 2 ĐVHT): sinh_viên_A (MSV_A) được 7.5 -> hiện 7.5 và cộng vào TBC."
    ),
    "pass_fail": (
        "Loại điểm: pass_fail (Đạt / Không đạt)\n\n"
        "Mục đích:\n"
        "  Quy đổi điểm sang Đ/KĐ theo ngưỡng Đạt và KHÔNG tính vào điểm tổng kết TBC.\n\n"
        "Khi nào nên dùng:\n"
        "  Dùng cho môn điều kiện/GDTC hoặc môn chỉ xét Đ/KĐ.\n\n"
        "Ví dụ:\n"
        "  mônA (MONA) đặt pass_fail, ngưỡng 5.0: sinh_viên_A (MSV_A) 4.5 -> KĐ, 6.0 -> Đ."
    ),
    "back": "Quay lại menu trước đó (tương đương nhấn phím Esc).",
}
COURSES_DETAIL_PREVIEWS = {
    "score_type": (
        "Chuyển đổi loại điểm của môn\n\n"
        "Mục đích:\n"
        "  Chuyển qua lại giữa numeric (có tính TBC) và pass_fail (không tính TBC).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi môn học cần chuyển sang xét Đ/KĐ hoặc ngược lại (dùng chung mọi lớp).\n\n"
        "Ví dụ:\n"
        "  Chuyển mônA (MONA) sang pass_fail -> cột vẫn giữ nguyên nhưng bỏ ĐVHT hàng 5."
    ),
    "pass_threshold": (
        "Cài đặt ngưỡng điểm coi là Đạt\n\n"
        "*** LƯU Ý QUAN TRỌNG — ÁP DỤNG TOÀN CỤC ***\n"
        "  Thay đổi mức điểm coi là Đạt sẽ lưu vào config/courses.toml và\n"
        "  ÁP DỤNG LUÔN CHO TẤT CẢ CÁC LỚP KHÁC có học môn này!\n\n"
        "Mục đích:\n"
        "  Đặt mức điểm tối thiểu được coi là 'Đ' (0..10, trống = mặc định 4.0).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi một môn yêu cầu điểm Đạt khác mức mặc định (vd: >= 5.0).\n\n"
        "Ví dụ:\n"
        "  Đặt ngưỡng 5.0 cho mônA (MONA): sinh_viên_A (MSV_A) được 4.8 -> KĐ."
    ),
    "credits": (
        "Cài đặt Số ĐVHT (tín chỉ)\n\n"
        "*** LƯU Ý QUAN TRỌNG — ÁP DỤNG TOÀN CỤC ***\n"
        "  Số ĐVHT lưu trong config/courses.toml và ÁP DỤNG CHUNG CHO TẤT CẢ CÁC LỚP KHÁC!\n\n"
        "Mục đích:\n"
        "  Đặt Số ĐVHT (số nguyên dương, vd: 1, 2, 3) cho môn học dùng chung trong\n"
        "  config/courses.toml để tính điểm TBC khi môn chưa có trong file output_example.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi môn mới nạp báo thiếu ĐVHT hoặc cần sửa lại số tín chỉ của môn.\n\n"
        "Ví dụ:\n"
        "  mônA (MONA) chưa có trong file mẫu -> nhập 2 hoặc 3 để tính TBC."
    ),
    "output_alias": (
        "Sửa tên môn trên báo cáo đầu ra\n\n"
        "Mục đích:\n"
        "  Đặt tên ngắn gọn hơn (output_alias) để hiển thị trên tiêu đề cột báo cáo\n"
        "  Excel đầu ra và tự khớp chính xác với file output_example ở những lần sau.\n\n"
        "Khi nào nên dùng:\n"
        "  Khi tên gốc trong file điểm input quá dài và bạn muốn báo cáo gọn đẹp hơn.\n\n"
        "Ví dụ:\n"
        "  mônA (MONA) có tên gốc 'TRIẾT HỌC MÁC - LÊ NIN' -> đặt 'Triết học I'\n"
        "  để cột bảng điểm xuất ra gọn gàng và dễ đọc hơn."
    ),
    "back": "Quay lại danh sách môn học (tương đương nhấn phím Esc).",
}
COURSES_NO_COURSES_FOUND = (
    "Chưa có danh sách môn học (input_courses) cho lớp '{class_key}'. "
    "Hãy thêm file bảng điểm vào input/{class_key}/ và chạy import trước."
)
COURSES_GLOBAL_NOTICE_TITLE = "LƯU Ý QUAN TRỌNG — CẤU HÌNH DÙNG CHUNG TOÀN HỆ THỐNG (config/courses.toml)"
COURSES_GLOBAL_NOTICE_LINES = (
    "Thay đổi {setting_label} cho môn {code} ({name})",
    "sẽ ÁP DỤNG LUÔN CHO TẤT CẢ CÁC LỚP KHÁC có học môn này!",
)
COURSES_THRESHOLD_GLOBAL_NOTICE_LINES = (
    "LƯU Ý QUAN TRỌNG — CẤU HÌNH DÙNG CHUNG TOÀN HỆ THỐNG (config/courses.toml)",
    "Thay đổi mức điểm coi là Đạt cho môn {code} ({name})",
    "sẽ ÁP DỤNG LUÔN CHO TẤT CẢ CÁC LỚP KHÁC có học môn này!",
)
COURSES_THRESHOLD_PROMPT = "Ngưỡng Đạt 0-10 (trống = mặc định {default}): "
COURSES_THRESHOLD_INVALID = "Giá trị ngưỡng Đạt không hợp lệ ('{value}'). Chỉ nhập số từ 0 đến 10 hoặc 'default'."
COURSES_CREDITS_PROMPT = "Nhập Số ĐVHT (số nguyên dương, vd 1, 2, 3 — nhấn Esc để hủy): "
COURSES_CREDITS_INVALID = (
    "Giá trị Số ĐVHT không hợp lệ ('{value}'). Chỉ nhập SỐ NGUYÊN DƯƠNG (1, 2, 3, ...), vui lòng nhập lại!"
)
COURSES_NUMERIC_NEEDS_CREDITS_NOTICE = (
    "Môn {code} ({name}) vừa chuyển sang 'numeric' (tính TBC) nhưng hiện chưa có Số ĐVHT. "
    "Hãy nhập Số ĐVHT ngay (hoặc nhấn Esc để nhập sau lúc xuất file):"
)
COURSES_NUMERIC_SKIPPED_CREDITS_WARNING = (
    "  [Cảnh báo] Môn {code} đã chuyển sang 'numeric' nhưng vẫn chưa có Số ĐVHT — "
    "chương trình sẽ hỏi lại Số ĐVHT ở bước xuất file (hoặc báo lỗi nếu xuất không tương tác)."
)
COURSES_CREDITS_UNSET_LABEL = "chưa đặt"
COURSES_OUTPUT_ALIAS_PROMPT = "Tên môn trên báo cáo đầu ra (trống = theo tên input): "
COURSES_OUTPUT_ALIAS_DEFAULT_LABEL = "{name} (mặc định)"
COURSES_UPDATED = (
    "[Cấu hình môn] Đã lưu {code} vào config/courses.toml (áp dụng chung cho TẤT CẢ CÁC LỚP): "
    "loại={score_type_label}, ĐVHT={credits_label}, "
    "ngưỡng Đạt={threshold_label}, tên đầu ra={output_alias_label}."
)
COURSES_THRESHOLD_DEFAULT_LABEL = "{value} (mặc định)"
COURSES_THRESHOLD_CUSTOM_LABEL = "{value} (riêng môn)"
EXAMPLE_RELATIVE_MATCH_CONFIRM = (
    "Môn học mã {code} có tên trong input là '{input_name}' nhưng chỉ tìm thấy "
    "'{example_name}' tương đối khớp. Khớp mã môn với cả hai tên gọi môn học này?"
)

CLASS_PICKER_ADD_NEW = "add_class\t+ Lớp chưa có trong danh sách? Thêm lớp mới"
CLASS_PICKER_BACK = "back\t← Quay lại menu chính"
CLASS_PICKER_HEADER_ADD = (
    "Chọn lớp hoặc thêm lớp mới (tự động quét lớp mới mỗi 3 giây khi bạn chép file điểm vào input/):"
)
CLASS_PICKER_PREVIEWS = {
    "add_class": (
        "Thêm lớp mới vào thư mục input/\n\n"
        "Mục đích:\n"
        "  Tạo nhanh thư mục lớp mới kèm thư mục con output_example/ và file\n"
        "  HUONG_DAN.txt (từ class_example), sau đó mở thẳng bằng Explorer / File Manager.\n\n"
        "Các bước thực hiện:\n"
        "  1. Nhập tên lớp (chỉ chữ cái không dấu & số, vd: phcnk3 -> PHCNK3).\n"
        "  2. Nhấn Enter để mở ngay thư mục lớp vừa tạo.\n"
        "  3. Chép thẳng file Excel (.xlsx) chứa dữ liệu điểm vào thư mục lớp\n"
        "     (KHÔNG bỏ vào thư mục con).\n"
        "  4. Chép file báo cáo mẫu (.xlsx) vào thư mục con output_example/ (nếu có).\n"
        "  5. Quay lại menu A-Z hoặc 1. import — lớp mới sẽ tự hiện trong danh sách."
    ),
    "back": "Quay lại menu chính (tương đương nhấn phím Esc).",
}
ADD_CLASS_INPUT_PROMPT = "Nhập tên lớp mới (chỉ chữ cái không dấu & số, vd PHCNK3): "
ADD_CLASS_INVALID_NAME = (
    "Tên lớp không hợp lệ ('{value}'). Chỉ nhập chữ cái không dấu (A-Z) và chữ số (0-9), "
    "không khoảng trắng hay ký tự đặc biệt, và không dùng tên 'class_example'."
)
ADD_CLASS_CREATED = "[Thêm lớp] Đã tạo sẵn thư mục lớp '{class_key}' tại: {path}"
ADD_CLASS_ALREADY_EXISTS = "[Thêm lớp] Thư mục lớp '{class_key}' đã tồn tại tại: {path}"
ADD_CLASS_OPEN_CONFIRM = "Mở thư mục '{path}' ngay để chép file bảng điểm vào?"
EXPORT_OPEN_FOLDER_CONFIRM = "Đã xuất báo cáo vào '{path}'. Mở thư mục chứa báo cáo ngay?"
EXPORT_UNCONFIGURED_BLANK_CONFIRM = (
    "Các môn [{codes}] chưa có trong config/courses.toml (chưa có file điểm input) và chưa có ĐVHT. "
    "Vẫn xuất file với các cột môn này để trống dữ liệu (giữ đủ cột đúng học kỳ, không thêm vào courses.toml)?"
)
EXPORT_UNASSIGNED_COURSES_TITLE = "PHÁT HIỆN MÔN HỌC MỚI CHƯA ĐƯỢC GÁN HỌC KỲ"
EXPORT_UNASSIGNED_COURSES_LINES = (
    "Các môn học sau mới được thêm vào lớp {class_key} nhưng chưa nằm trong Học kỳ 1 hay Học kỳ 2:",
    "{items}",
    "Cần gán mỗi môn vào một học kỳ trước khi xuất bảng điểm.",
    "Hệ thống đang chuyển hướng sang mục 7 (Cấu hình môn học theo học kỳ) để bạn thao tác.",
)
EXPORT_UNASSIGNED_COURSES_CLI_ERROR = (
    "Các môn học sau của lớp {class_key} chưa được gán vào Học kỳ 1 hoặc Học kỳ 2: {codes}. "
    "Hãy chạy 'gradeflow curriculum {class_key}' (hoặc mở mục 7) để gán học kỳ trước khi xuất file."
)
OPEN_FOLDER_FALLBACK = "  [Ghi chú] Không thể tự mở trình quản lý tệp trên môi trường này. Đường dẫn thư mục: {path}"

CURRICULUM_SUBMENU_HEADER = "Cấu hình môn học theo học kỳ cho lớp {class_key} (HK1: {hk1_count} môn | HK2: {hk2_count} môn):"
CURRICULUM_OPT_HK1_FMT = "hk1\t1. Chọn môn Học kỳ 1 (Hiện tại: {count} môn)"
CURRICULUM_OPT_HK2_FMT = "hk2\t2. Chọn môn Học kỳ 2 (Hiện tại: {count} môn)"
CURRICULUM_OPT_RESET_HK1 = "reset_hk1\t3. Reset — Để trống danh sách môn Học kỳ 1"
CURRICULUM_OPT_RESET_HK2 = "reset_hk2\t4. Reset — Để trống danh sách môn Học kỳ 2"
CURRICULUM_BACK_TO_MAIN = "back\t← Quay lại menu chính"
CURRICULUM_PICKER_HEADER = (
    "Chọn các môn thuộc Học kỳ {semester} cho lớp {class_key} "
    "(tự ẩn các môn đã chọn ở Học kỳ {other_semester}):"
)
CURRICULUM_SUBMENU_PREVIEWS = {
    "hk1": (
        "1. Chọn môn Học kỳ 1\n\n"
        "Mục đích:\n"
        "  Chọn các môn thuộc HK1 và thứ tự cột xuất ra cho lớp (tự chọn sẵn\n"
        "  các môn đang có trong file cấu hình và ẩn các môn đang ở HK2).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi thêm môn mới vào HK1, sắp xếp lại thứ tự cột, hoặc chuyển môn từ HK2 về HK1.\n\n"
        "Ví dụ:\n"
        "  Bấm Tab chọn mônA (MONA) trước -> cột MONA đứng đầu tiên ở HK1."
    ),
    "hk2": (
        "2. Chọn môn Học kỳ 2\n\n"
        "Mục đích:\n"
        "  Chọn các môn thuộc HK2 và thứ tự cột xuất ra cho lớp (tự chọn sẵn\n"
        "  các môn đang có trong file cấu hình và ẩn các môn đang ở HK1).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi bắt đầu có bảng điểm HK2 hoặc cần phân bổ lại các môn sang HK2.\n\n"
        "Ví dụ:\n"
        "  Bấm Tab chọn mônA (MONA) vào HK2 -> file xuất tô màu cam đào của HK2."
    ),
    "reset_hk1": (
        "3. Reset — Để trống danh sách môn Học kỳ 1\n\n"
        "Mục đích:\n"
        "  Xóa trắng toàn bộ danh sách môn đã gán cho Học kỳ 1 của lớp hiện tại\n"
        "  (không xóa dữ liệu điểm trong SQLite hay danh mục courses.toml).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi muốn chọn lại danh sách môn HK1 từ đầu hoặc chuyển toàn bộ môn sang HK2.\n\n"
        "Ví dụ:\n"
        "  Reset HK1 -> mônA (MONA) được giải phóng để chọn lại ở HK1 hoặc HK2."
    ),
    "reset_hk2": (
        "4. Reset — Để trống danh sách môn Học kỳ 2\n\n"
        "Mục đích:\n"
        "  Xóa trắng toàn bộ danh sách môn đã gán cho Học kỳ 2 của lớp hiện tại\n"
        "  (không xóa dữ liệu điểm trong SQLite hay danh mục courses.toml).\n\n"
        "Khi nào nên dùng:\n"
        "  Khi lớp chưa có môn HK2 hoặc muốn giải phóng môn từ HK2 về HK1.\n\n"
        "Ví dụ:\n"
        "  Reset HK2 -> mônA (MONA) được giải phóng để chọn lại vào HK1."
    ),
    "back": "Quay lại menu chính (tương đương nhấn phím Esc).",
}
CURRICULUM_CONFIRM_PROMPT = "Xác nhận lưu danh sách môn Học kỳ {semester} cho lớp {class_key}?"
CURRICULUM_RESET_CONFIRM_PROMPT = "Sẽ reset/làm trống danh sách môn học đã chọn cho HK {semester}. Xác nhận thực hiện?"
CURRICULUM_SAVED = "[Học kỳ] Đã lưu danh sách môn Học kỳ {semester} cho lớp {class_key} ({count} môn)."
CURRICULUM_NO_COURSES = (
    "Chưa có danh sách môn học (input_courses) của lớp trong file cấu hình lớp. "
    "Hãy thêm file bảng điểm vào input/ và chạy import trước."
)
CLASS_INPUT_COURSES_PRUNED_TITLE = "ĐÃ LOẠI BỎ MÔN KHÔNG CÒN TRONG INPUT CỦA LỚP"
CLASS_INPUT_COURSES_PRUNED_LINES = (
    "Các môn sau đã nằm trong HK1/HK2 của lớp {class_key} nhưng không còn trong thư mục input/:",
    "{items}",
    "Hệ thống đã tự động loại bỏ các môn này khỏi danh sách HK1/HK2 trong config/classes/{class_key}.toml.",
)
CURRICULUM_OVERLAP_ERROR = "Lỗi cấu hình học kỳ: các mã môn sau bị trùng giữa HK1 và HK2: {codes}."
CURRICULUM_CANCELLED_CONFIRM = "Đã hủy — không lưu thay đổi cấu hình học kỳ."
