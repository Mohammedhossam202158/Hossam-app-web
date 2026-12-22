@echo off
cd /d "%~dp0"
echo Creating the shortcut with the ship icon...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0create_shortcut.ps1"
echo.
pause
