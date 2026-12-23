#!/usr/bin/env bash
# Idempotent GradeFlow installer:
#   1. Ensure runtime directories (input/, output/, data/) & bootstrap local config/*.toml from *.example.toml
#   2. uv sync (--no-dev by default in release packages, --dev in dev repo)
#   3. python3 scripts/fetch_vendor.py (skips if matching version already bundled)
#   4. Symlink $HOME/.local/bin/gradeflow -> <GradeFlow>/gradeflow.sh
#   5. Create $HOME/.local/share/applications/gradeflow.desktop with SVG icon & pause-on-exit
# Use --uninstall to remove symlink and desktop entry safely.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCHER_TARGET="$SCRIPT_DIR/gradeflow.sh"
BIN_DIR="$HOME/.local/bin"
SYMLINK_PATH="$BIN_DIR/gradeflow"
DESKTOP_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$DESKTOP_DIR/gradeflow.desktop"
ICON_PATH="$SCRIPT_DIR/assets/icons/gradeflow.svg"

if [ -f "$SCRIPT_DIR/.gradeflow-release" ]; then
    SYNC_FLAG="--no-dev"
else
    SYNC_FLAG="--dev"
fi

for arg in "$@"; do
    case "$arg" in
        --uninstall)
            if [ -L "$SYMLINK_PATH" ]; then
                rm -f "$SYMLINK_PATH"
                echo "[Hoàn tất] Đã gỡ symlink: $SYMLINK_PATH"
            else
                echo "[Bỏ qua] Không tìm thấy symlink tại: $SYMLINK_PATH"
            fi
            if [ -f "$DESKTOP_FILE" ]; then
                rm -f "$DESKTOP_FILE"
                echo "[Hoàn tất] Đã gỡ biểu tượng menu: $DESKTOP_FILE"
            fi
            exit 0
            ;;
        --no-dev)
            SYNC_FLAG="--no-dev"
            ;;
        --dev)
            SYNC_FLAG="--dev"
            ;;
        *)
            echo "[Lỗi] Cờ không hợp lệ: $arg (hỗ trợ: --dev, --no-dev, --uninstall)" >&2
            exit 2
            ;;
    esac
done

if ! command -v uv >/dev/null 2>&1; then
    echo "[Lỗi] Không tìm thấy công cụ 'uv' trên PATH." >&2
    echo "Hãy cài đặt uv trước rồi chạy lại ./install.sh:" >&2
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    exit 1
fi

mkdir -p "$SCRIPT_DIR/input" "$SCRIPT_DIR/output" "$SCRIPT_DIR/data"

if [ -f "$SCRIPT_DIR/config/rules.example.toml" ] && [ ! -f "$SCRIPT_DIR/config/rules.toml" ]; then
    cp "$SCRIPT_DIR/config/rules.example.toml" "$SCRIPT_DIR/config/rules.toml"
fi
if [ -f "$SCRIPT_DIR/config/courses.example.toml" ] && [ ! -f "$SCRIPT_DIR/config/courses.toml" ]; then
    cp "$SCRIPT_DIR/config/courses.example.toml" "$SCRIPT_DIR/config/courses.toml"
fi

echo "[1/4] Đồng bộ môi trường Python bằng uv ($SYNC_FLAG)..."
(cd "$SCRIPT_DIR" && uv sync "$SYNC_FLAG")

echo "[2/4] Kiểm tra / tải binary vendor (fzf, gum)..."
python3 "$SCRIPT_DIR/scripts/fetch_vendor.py"

echo "[3/4] Tạo symlink $SYMLINK_PATH -> $LAUNCHER_TARGET..."
chmod +x "$LAUNCHER_TARGET"
mkdir -p "$BIN_DIR"
ln -sf "$LAUNCHER_TARGET" "$SYMLINK_PATH"

echo "[4/4] Tạo lối tắt menu ứng dụng $DESKTOP_FILE..."
mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=GradeFlow
Comment=Công cụ tổng hợp bảng điểm học phần Excel/SQLite
Exec=env GRADEFLOW_PAUSE_ON_EXIT=1 "$LAUNCHER_TARGET"
Icon=$ICON_PATH
Terminal=true
Categories=Office;Education;Utility;
StartupNotify=false
EOF
chmod 644 "$DESKTOP_FILE"

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
        echo "[Lưu ý] '$BIN_DIR' chưa có trong PATH. Hãy thêm dòng sau vào ~/.bashrc hoặc ~/.zshrc:"
        echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
        ;;
esac

echo "[Hoàn tất] Đã cài xong GradeFlow. Gõ 'gradeflow' hoặc mở GradeFlow từ menu ứng dụng."
