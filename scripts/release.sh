#!/usr/bin/env bash
# Validate tag, check clean git state, run tests, create annotated tag, and push to origin.
set -euo pipefail

TAG="${1:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GRADEFLOW_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

if [ -z "$TAG" ]; then
    echo "[Lỗi] Thiếu tag phiên bản. Cách dùng: make release TAG=vX.Y.Z" >&2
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
    echo "[Lỗi] Tag '$TAG' đã tồn tại cục bộ." >&2
    exit 1
fi

echo "[1/3] Chạy bộ kiểm thử (make test)..."
make test

echo "[2/3] Tạo annotated tag '$TAG'..."
git tag -a "$TAG" -m "Release $TAG"

echo "[3/4] Đẩy commit hiện tại lên origin..."
git push origin HEAD

echo "[4/4] Đẩy tag '$TAG' lên origin để kích hoạt GitHub Actions release..."
git push origin "$TAG"

echo "[Hoàn tất] Đã phát hành tag '$TAG'."
