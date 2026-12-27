#!/bin/sh
set -eu

cd /app
mkdir -p "$HOME/.local/share"
unset PYTHONPATH ZOIB_LIBRARY
exec /app/venv/bin/python -B -m zoia_lib.backend.startup "$@"
