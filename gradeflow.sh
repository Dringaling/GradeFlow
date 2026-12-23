#!/usr/bin/env bash
# Symlinked into $HOME/.local/bin/gradeflow by install.sh and launched by gradeflow.desktop.
# Auto-updates via scripts/self_update.py (when installed from release), then runs 'uv run gradeflow'.
# When GRADEFLOW_PAUSE_ON_EXIT=1 (e.g., from Applications menu), pauses for Enter before closing terminal.
set -euo pipefail

SOURCE_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
GRADEFLOW_ROOT="$(cd "$(dirname "$SOURCE_PATH")" && pwd)"

if [ "${GRADEFLOW_PAUSE_ON_EXIT:-0}" = "1" ]; then
    trap 'printf "\nNhấn Enter để đóng cửa sổ..."; read -r _ || true' EXIT
fi

cd "$GRADEFLOW_ROOT"

if [ -f "$GRADEFLOW_ROOT/scripts/self_update.py" ] && [ "${GRADEFLOW_NO_UPDATE:-0}" != "1" ]; then
    if command -v python3 >/dev/null 2>&1; then
        python3 "$GRADEFLOW_ROOT/scripts/self_update.py" --root "$GRADEFLOW_ROOT" || true
    fi
fi

if [ "${GRADEFLOW_PAUSE_ON_EXIT:-0}" = "1" ]; then
    uv run gradeflow "$@"
else
    exec uv run gradeflow "$@"
fi
