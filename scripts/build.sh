#!/usr/bin/env bash
# Build a standalone app with PyInstaller on the CURRENT OS (no cross-compiling).
# Output: macOS  dist/OrgStack.app (+ dist/OrgStack-macOS.zip)
#         Linux  dist/OrgStack-Linux.tar.gz
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"
"$PY" -m pip install -q -r requirements.txt "pyinstaller>=6,<7"
rm -rf build dist
"$PY" -m PyInstaller --noconfirm orgstack.spec
case "$(uname -s)" in
  Darwin)
    (cd dist && ditto -c -k --keepParent "OrgStack.app" OrgStack-macOS.zip)
    echo "Built: dist/OrgStack.app and dist/OrgStack-macOS.zip" ;;
  Linux)
    tar -C dist -czf dist/OrgStack-Linux.tar.gz OrgStack
    echo "Built: dist/OrgStack-Linux.tar.gz" ;;
  *) echo "Built: dist/OrgStack" ;;
esac
