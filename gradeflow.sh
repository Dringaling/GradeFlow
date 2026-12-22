#!/usr/bin/env bash
# Symlinked into $HOME/.local/bin/gradeflow by install.sh.
# Always invokes 'make run' from the real GradeFlow directory.
set -euo pipefail

SOURCE_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
GRADEFLOW_ROOT="$(cd "$(dirname "$SOURCE_PATH")" && pwd)"

cd "$GRADEFLOW_ROOT"
exec make run
