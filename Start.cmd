@echo off
setlocal
cd /d "%~dp0"
set "UNDERWRITING_CODE_ROOT=%CD%"
if not exist "..\Underwriting Desk\Underwriting Desk.exe" (
  echo Keep this checkout next to the Underwriting Desk application folder.
  pause
  exit /b 1
)
start "" "..\Underwriting Desk\Underwriting Desk.exe"
