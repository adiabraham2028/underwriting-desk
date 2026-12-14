@echo off
setlocal
cd /d "%~dp0"
git pull --ff-only
if errorlevel 1 (
  echo Update stopped. Your local work has not been changed.
  pause
  exit /b 1
)
call "%~dp0Start.cmd"
