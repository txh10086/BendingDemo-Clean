@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0bending_demo\start.ps1" -Port 8775 -NoBrowser
if errorlevel 1 (
  pause
  exit /b 1
)
start "" "http://127.0.0.1:8775/automatic.html"
