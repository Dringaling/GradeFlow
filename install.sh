#!/usr/bin/env bash
# Idempotent GradeFlow installer:
#   1. uv sync (--dev by default, or --no-dev)
#   2. python3 scripts/fetch_vendor.py (skips if matching version already installed)
#   3. Symlink $HOME/.local/bin/gradeflow -> <GradeFlow>/gradeflow.sh
# Use --uninstall to remove the symlink safely.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCHER_TARGET="$SCRIPT_DIR/gradeflow.sh"
BIN_DIR="$HOME/.local/bin"
SYMLINK_PATH="$BIN_DIR/gradeflow"
SYNC_FLAG="--dev"

for arg in "$@"; do
    case "$arg" in
        --uninstall)
            if [ -L "$SYMLINK_PATH" ]; then
                rm -f "$SYMLINK_PATH"
                echo "[Hoàn tất] Đã gỡ symlink: $SYMLINK_PATH"
            else
                echo "[Bỏ qua] Không tìm thấy symlink tại: $SYMLINK_PATH"
            fi
            exit 0
            ;;
        --no-dev)
            SYNC_FLAG="--no-dev"
            ;;
        *)
            echo "[Lỗi] Cờ không hợp lệ: $arg (hỗ trợ: --no-dev, --uninstall)" >&2
            exit 2
            ;;
    esac
done

echo "[1/3] Đồng bộ môi trường Python bằng uv ($SYNC_FLAG)..."
(cd "$SCRIPT_DIR" && uv sync "$SYNC_FLAG")

echo "[2/3] Kiểm tra / tải binary vendor (fzf, gum)..."
python3 "$SCRIPT_DIR/scripts/fetch_vendor.py"

echo "[3/3] Tạo symlink $SYMLINK_PATH -> $LAUNCHER_TARGET..."
mkdir -p "$BIN_DIR"
ln -sf "$LAUNCHER_TARGET" "$SYMLINK_PATH"

case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *)
        echo "[Lưu ý] '$BIN_DIR' chưa có trong PATH. Hãy thêm dòng sau vào ~/.bashrc hoặc ~/.zshrc:"
        echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
        ;;
esac

echo "[Hoàn tất] Đã cài xong GradeFlow. Gõ 'gradeflow' từ bất kỳ thư mục nào để chạy."
