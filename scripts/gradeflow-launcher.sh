#!/usr/bin/env bash
# Symlink this script into ~/.local/bin/gradeflow or ~/.local/bin/nicotal-gradeflow
# to run GradeFlow from any directory while keeping cwd anchored to GradeFlow/.
set -euo pipefail

SOURCE_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
SCRIPT_DIR="$(cd "$(dirname "$SOURCE_PATH")" && pwd)"
GRADEFLOW_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

if ! command -v uv >/dev/null 2>&1; then
    echo "Lỗi: Không tìm thấy 'uv' trong PATH. Hãy cài uv trước khi chạy GradeFlow." >&2
    exit 1
fi

cd "$GRADEFLOW_ROOT"
exec uv run gradeflow "$@"
