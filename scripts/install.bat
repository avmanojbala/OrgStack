@echo off
rem OrgStack installer for Windows.
rem Creates .\venv, installs requirements into it and validates the install.
rem Never touches global Python packages, your database, or stored credentials.
setlocal
cd /d "%~dp0\.."

echo ==^> Looking for Python 3.12 or newer
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo error: Python 3.12+ not found. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^).
  exit /b 1
)
%PY% --version

if exist venv\Scripts\python.exe (
  echo ==^> Reusing existing virtual environment .\venv
) else (
  echo ==^> Creating virtual environment .\venv
  %PY% -m venv venv || (echo error: could not create the virtual environment. & exit /b 1)
)

echo ==^> Installing dependencies into .\venv ^(this can take a few minutes^)
venv\Scripts\python.exe -m pip install --quiet --upgrade pip || exit /b 1
venv\Scripts\python.exe -m pip install -r requirements.txt || (echo error: dependency installation failed. & exit /b 1)

echo ==^> Validating installation
set "QT_QPA_PLATFORM=offscreen"
venv\Scripts\python.exe -c "import PySide6.QtWidgets, httpx, jwt, keyring, cryptography; from app.main_window import MainWindow; print('All imports OK')" || (echo error: validation failed. & exit /b 1)

echo.
echo Installation complete.
echo.
echo   Launch:  scripts\run.bat
echo   or:      venv\Scripts\python.exe main.py
echo.
endlocal
