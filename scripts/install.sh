#!/usr/bin/env bash
# OrgStack installer for macOS and Linux.
# Creates ./venv, installs requirements into it and validates the install.
# Never touches global Python packages, your database, or stored credentials.
set -euo pipefail

cd "$(dirname "$0")/.."
MIN_MAJOR=3; MIN_MINOR=12

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

OS="$(uname -s)"
case "$OS" in
  Darwin) say "Detected macOS" ;;
  Linux)  say "Detected Linux" ;;
  *)      die "Unsupported OS '$OS'. On Windows use scripts\\install.bat." ;;
esac

say "Looking for Python ${MIN_MAJOR}.${MIN_MINOR}+"
PY=""
for cand in python3.13 python3.12 python3 python; do
  if command -v "$cand" >/dev/null 2>&1 &&
     "$cand" -c "import sys; sys.exit(0 if sys.version_info >= ($MIN_MAJOR, $MIN_MINOR) else 1)" 2>/dev/null; then
    PY="$cand"; break
  fi
done
if [ -z "$PY" ]; then
  if [ "$OS" = Darwin ]; then
    die "Python ${MIN_MAJOR}.${MIN_MINOR}+ not found. Install it from https://www.python.org/downloads/ or with: brew install python@3.12"
  fi
  die "Python ${MIN_MAJOR}.${MIN_MINOR}+ not found. e.g. Debian/Ubuntu: sudo apt install python3 python3-venv python3-pip"
fi
say "Using $($PY --version) ($(command -v "$PY"))"

"$PY" -c "import venv, ensurepip" 2>/dev/null ||
  die "The 'venv'/'ensurepip' modules are missing. Debian/Ubuntu: sudo apt install python3-venv"

if [ "$OS" = Linux ]; then
  say "Checking Qt runtime libraries (warnings only)"
  if command -v ldconfig >/dev/null 2>&1; then
    for lib in libxcb-cursor.so.0 libxkbcommon.so.0 libGL.so.1 libEGL.so.1 libfontconfig.so.1; do
      ldconfig -p 2>/dev/null | grep -q "$lib" ||
        warn "$lib not found - the GUI may fail to start. Debian/Ubuntu: sudo apt install libxcb-cursor0 libxkbcommon0 libgl1 libegl1 libfontconfig1"
    done
  fi
  ldconfig -p 2>/dev/null | grep -qE "libsecret-1|libdbus-1" ||
    warn "No Secret Service libraries found. Saving credentials needs gnome-keyring or KWallet running (see README)."
fi

if [ -x venv/bin/python ]; then
  say "Reusing existing virtual environment ./venv"
else
  say "Creating virtual environment ./venv"
  "$PY" -m venv venv
fi

say "Installing dependencies into ./venv (this can take a few minutes)"
venv/bin/python -m pip install --quiet --upgrade pip
venv/bin/python -m pip install -r requirements.txt

say "Validating installation"
QT_QPA_PLATFORM=offscreen venv/bin/python - <<'PYEOF'
import importlib, sys
for mod in ("PySide6.QtWidgets", "httpx", "jwt", "keyring", "cryptography"):
    importlib.import_module(mod)
from app.main_window import MainWindow  # noqa: F401  (imports the whole UI)
print("All imports OK on Python", sys.version.split()[0])
PYEOF

cat <<'END_MSG'

Installation complete.

  Launch:     ./scripts/run.sh
  or:         source venv/bin/activate && python main.py
  Run tests:  venv/bin/python -m pip install -r requirements-dev.txt
              QT_QPA_PLATFORM=offscreen venv/bin/python -m pytest tests


END_MSG
