@echo off
rem Build a standalone Windows app with PyInstaller. Output: dist\OrgStack-Windows.zip
setlocal
cd /d "%~dp0\.."
set "PY=venv\Scripts\python.exe"
if not exist %PY% set "PY=python"
%PY% -m pip install -q -r requirements.txt "pyinstaller>=6,<7" || exit /b 1
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
%PY% -m PyInstaller --noconfirm orgstack.spec || exit /b 1
powershell -NoProfile -Command "Compress-Archive -Path 'dist\OrgStack' -DestinationPath 'dist\OrgStack-Windows.zip' -Force" || exit /b 1
echo Built: dist\OrgStack-Windows.zip
endlocal
