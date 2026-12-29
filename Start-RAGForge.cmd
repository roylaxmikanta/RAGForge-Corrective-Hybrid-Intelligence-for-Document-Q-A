@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Complete the Python installation steps in README.md first.
  if not defined RAGFORGE_NO_PAUSE pause
  exit /b 1
)
".venv\Scripts\python.exe" -m deploy.manage start
set "rc=%errorlevel%"
if not defined RAGFORGE_NO_PAUSE pause
exit /b %rc%
