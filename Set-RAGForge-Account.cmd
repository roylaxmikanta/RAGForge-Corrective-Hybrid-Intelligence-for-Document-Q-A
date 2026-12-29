@echo off
setlocal
cd /d "%~dp0"
title RAGForge - dedicated ngrok Free account
powershell.exe -NoProfile -File "%~dp0deploy\account.ps1"
if errorlevel 1 (
  echo RAGForge credentials were not updated.
  pause
  exit /b 1
)
echo Account saved locally. RAGForge will now check the connection.
call "%~dp0Start-RAGForge.cmd"
