#!/usr/bin/env bash
# Launch OrgStack (macOS / Linux) from the project virtual environment.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -x venv/bin/python ]; then
  echo "No virtual environment found. Run ./scripts/install.sh first." >&2
  exit 1
fi
exec venv/bin/python main.py "$@"
