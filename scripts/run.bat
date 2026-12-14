@echo off
rem Launch OrgStack (Windows) from the project virtual environment.
cd /d "%~dp0\.."
if not exist venv\Scripts\python.exe (
  echo No virtual environment found. Run scripts\install.bat first.
  exit /b 1
)
venv\Scripts\python.exe main.py %*
