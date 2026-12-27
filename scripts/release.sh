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

TAG_EXISTS_LOCAL=0
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null 2>&1; then
    if [ "$FORCE" -ne 1 ]; then
        echo "[Lỗi] Tag '$TAG' đã tồn tại cục bộ. Dùng FORCE=1 (hoặc --force) nếu muốn ghi đè." >&2
        exit 1
    fi
    TAG_EXISTS_LOCAL=1
fi

echo "[1/5] Chạy bộ kiểm thử (make test) trước khi nâng phiên bản..."
make test

EXPECTED_VERSION="${TAG#v}"
PYPROJECT_VERSION="$(python3 -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("pyproject.toml").read_text("utf-8"))["project"]["version"])')"
RELEASE_BUMPED=0

echo "[2/5] Đồng bộ phiên bản '$EXPECTED_VERSION' (nếu cần)..."
if [ "$PYPROJECT_VERSION" != "$EXPECTED_VERSION" ]; then
    echo "[Sync] Nâng version trong pyproject.toml: '$PYPROJECT_VERSION' -> '$EXPECTED_VERSION'..."
    python3 -c '
import pathlib, re, sys
ver = sys.argv[1]
p = pathlib.Path("pyproject.toml")
text = p.read_text(encoding="utf-8")
new_text, count = re.subn(r"(?m)^(version\s*=\s*\")[^\"]+(\")", rf"\g<1>{ver}\g<2>", text, count=1)
if count != 1:
    raise SystemExit("Không tìm thấy dòng version trong pyproject.toml")
p.write_text(new_text, encoding="utf-8")
' "$EXPECTED_VERSION"
    RELEASE_BUMPED=1
fi

if ! uv lock --check >/dev/null 2>&1; then
    echo "[Sync] Cập nhật uv.lock theo phiên bản '$EXPECTED_VERSION'..."
    uv lock
    RELEASE_BUMPED=1
fi

if [ "$RELEASE_BUMPED" -eq 1 ]; then
    git add pyproject.toml uv.lock
    git commit -m "chores: bump release version $EXPECTED_VERSION"
fi

if [ "$TAG_EXISTS_LOCAL" -eq 1 ] && [ "$FORCE" -eq 1 ]; then
    echo "[Force] Xóa tag cục bộ '$TAG'..."
    git tag -d "$TAG"
fi

if [ "$FORCE" -eq 1 ]; then
    echo "[Force] Xóa tag '$TAG' trên origin (nếu có)..."
    git push origin ":refs/tags/$TAG" || true
fi

echo "[3/5] Tạo annotated tag '$TAG'..."
git tag -a "$TAG" -m "Release $TAG"

echo "[4/5] Đẩy commit hiện tại lên origin..."
git push origin HEAD

echo "[5/5] Đẩy tag '$TAG' lên origin để kích hoạt GitHub Actions release..."
git push origin "$TAG"

echo "[Hoàn tất] Đã phát hành tag '$TAG'."
