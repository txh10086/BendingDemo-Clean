@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0bending_demo\stop.ps1" %*
set "DEMO_EXIT=%errorlevel%"
if not "%DEMO_EXIT%"=="0" pause
exit /b %DEMO_EXIT%
