#!/usr/bin/env bash
# Validate tag, check clean git state, run tests, create annotated tag, and push commit + tag to origin.
# Supports '--force' (or FORCE=1 via make release) to delete and recreate an existing local/remote tag.
set -euo pipefail

TAG="${1:-}"
FORCE=0
shift || true
for arg in "$@"; do
    case "$arg" in
        --force)
            FORCE=1
            ;;
        *)
            echo "[Lỗi] Cờ không hợp lệ: $arg (hỗ trợ: --force)" >&2
            exit 2
            ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GRADEFLOW_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

if [ -z "$TAG" ]; then
    echo "[Lỗi] Thiếu tag phiên bản. Cách dùng: make release TAG=vX.Y.Z [FORCE=1]" >&2
    exit 2
fi

if ! [[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "[Lỗi] Định dạng tag '$TAG' không hợp lệ. Phải đúng dạng vX.Y.Z (ví dụ: v0.1.0)." >&2
    exit 2
fi

cd "$GRADEFLOW_ROOT"

if [ -n "$(git status --porcelain)" ]; then
    echo "[Lỗi] Working tree chưa sạch. Hãy commit hoặc stash mọi thay đổi trước khi release '$TAG'." >&2
    exit 1
fi

if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null 2>&1; then
    if [ "$FORCE" -eq 1 ]; then
        echo "[Force] Xóa tag cục bộ '$TAG'..."
        git tag -d "$TAG"
    else
        echo "[Lỗi] Tag '$TAG' đã tồn tại cục bộ. Dùng FORCE=1 (hoặc --force) nếu muốn ghi đè." >&2
        exit 1
    fi
fi

echo "[1/4] Chạy bộ kiểm thử (make test)..."
make test

if [ "$FORCE" -eq 1 ]; then
    echo "[Force] Xóa tag '$TAG' trên origin (nếu có)..."
    git push origin ":refs/tags/$TAG" || true
fi

echo "[2/4] Tạo annotated tag '$TAG'..."
git tag -a "$TAG" -m "Release $TAG"

echo "[3/4] Đẩy commit hiện tại lên origin..."
git push origin HEAD

echo "[4/4] Đẩy tag '$TAG' lên origin để kích hoạt GitHub Actions release..."
git push origin "$TAG"

echo "[Hoàn tất] Đã phát hành tag '$TAG'."
