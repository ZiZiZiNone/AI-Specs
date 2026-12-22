#!/usr/bin/env bash
set -euo pipefail

SPEC_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN="python"
else
  echo "[AI-Specs pre-commit] Python interpreter not found (need python3 or python)." >&2
  exit 1
fi
echo "[AI-Specs pre-commit] Running unified quality gate..."
"$PYTHON_BIN" "$SPEC_ROOT/scripts/check-all.py" "$SPEC_ROOT"
