@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================================
echo   CorrespondenceSystem - Auto Update and Launch Desktop
echo ========================================================
echo.

set "HAD_WARN=0"

where git >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Git is not installed on this computer.
  echo         Cannot pull updates automatically.
  set "HAD_WARN=1"
  goto :check_venv
)

if not exist ".git" (
  echo [ERROR] This folder is not linked to Git.
  set "HAD_WARN=1"
  goto :check_venv
)

echo [1/4] Checking for updates from GitHub...
git fetch origin main
if errorlevel 1 (
  echo.
  echo [WARN] Could not connect to GitHub. Check internet or GitHub login.
  echo        Will try to launch the current local version instead.
  set "HAD_WARN=1"
  goto :check_venv
)

git diff --quiet
if errorlevel 1 goto :dirty
git diff --cached --quiet
if errorlevel 1 goto :dirty

git pull --ff-only origin main
if errorlevel 1 (
  echo.
  echo [ERROR] Automatic update failed because local and remote branches diverged.
  echo         Please review the message above or send a screenshot.
  echo.
  git status -sb
  echo.
  pause
  exit /b 1
)
echo [OK] Code is up to date.
goto :check_venv

:dirty
echo.
echo [WARN] You have uncommitted local changes, so automatic update was skipped to protect your work:
git status -sb
echo.
set "HAD_WARN=1"

:check_venv
echo [2/4] Checking Python environment...
if not exist ".venv\Scripts\python.exe" (
  echo [INFO] First-time setup: creating virtual environment via run.bat...
  call "%~dp0run.bat"
  if errorlevel 1 (
    echo.
    echo [ERROR] Failed to prepare Python environment.
    pause
    exit /b 1
  )
  exit /b 0
)

echo [3/4] Checking required packages...
fc /b "requirements.txt" ".venv\requirements.installed.txt" >nul 2>&1
if errorlevel 1 (
  echo [INFO] Updating Python packages from requirements.txt...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install or update Python packages.
    echo         Check your internet connection and review the error above.
    pause
    exit /b 1
  )
  copy /y "requirements.txt" ".venv\requirements.installed.txt" >nul 2>&1
  echo ok> ".venv\ready.txt"
)

".venv\Scripts\python.exe" -c "import PySide6, sqlalchemy, app"
if errorlevel 1 (
  echo.
  echo [ERROR] Startup check failed. See the Python error above.
  pause
  exit /b 1
)

if "%HAD_WARN%"=="1" (
  echo.
  echo Press any key to launch the local Desktop App anyway, or close this window to cancel.
  pause
)

echo [4/4] Launching Desktop Application...
start "" ".venv\Scripts\pythonw.exe" main.py
exit /b 0
