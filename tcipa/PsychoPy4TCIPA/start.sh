#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$SCRIPT_DIR"

PYTHON="${TCIPA_PYTHON:-$SCRIPT_DIR/.venv-psychopy/bin/python}"
if [ ! -x "$PYTHON" ]; then
    printf '%s\n' "Python environment missing: $PYTHON" \
        'Create .venv-psychopy with Python 3.11 first; see README.md.' >&2
    exit 1
fi

exec "$PYTHON" "$SCRIPT_DIR/main.py" "$@"
