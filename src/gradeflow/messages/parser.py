"""Vietnamese messages for score sheet, output example, and roster parsers."""

FILE_NOT_FOUND = "Không tìm thấy file đầu vào: {path}."
UNREADABLE_WORKBOOK = "Không thể mở file bảng tính '{path}': {detail}."
MISSING_STUDENT_HEADER = "Không tìm thấy hàng tiêu đề chứa 'MÃ SV' trong file '{file_name}'."
MISSING_OBJECT_CODE = "Không tìm thấy thông tin 'ĐỐI TƯỢNG:' trong file '{file_name}'."
MISSING_CREDIT_ROW = "Không tìm thấy hàng nhãn Số ĐVHT/ĐVHP/Tín chỉ trong file mẫu '{file_name}'."
MISSING_COURSE_MERGES = "Không tìm thấy cặp ô gộp môn học hợp lệ trong file mẫu '{file_name}'."
FORMULA_MISMATCH = (
    "Lệch điểm học phần môn {course_code} của SV {student_id}: "
    "ĐIỂM HP={hp_score}, tính lại từ CK/TH={expected_score}."
)
UNSUPPORTED_ROSTER_EXT = (
    "Định dạng file danh sách lớp không được hỗ trợ ('{ext}') tại '{file_name}'. "
    "Chỉ hỗ trợ .xlsx, .xls hoặc .csv."
)
MISSING_ROSTER_HEADER = "Không tìm thấy hàng tiêu đề hợp lệ (cần 'Mã SV') trong file '{file_name}'."
MISSING_COMPONENT_WEIGHTS = (
    "File '{file_name}' không có cột 'ĐIỂM HP', 'XẾP LOẠI' và không tìm thấy cột điểm thành phần có '%' trọng số."
)
INVALID_COMPONENT_WEIGHTS = (
    "File '{file_name}' có tổng trọng số các cột điểm thành phần bằng {total_pct}% (khác 100%). "
    "Không tự tính ĐIỂM HP."
)
MISSING_COMPONENT_SCORE = (
    "Môn {course_code}, SV {student_id}: thiếu hoặc không đọc được điểm thành phần ở cột '{column}'."
)
