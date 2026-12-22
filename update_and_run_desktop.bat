@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================================
echo   CorrespondenceSystem - Update & Launch Desktop App
echo ========================================================

where git >nul 2>&1
if errorlevel 1 (
  echo [INFO] Git is not installed; launching local Desktop app directly...
  goto :launch
)

if not exist ".git" (
  echo [INFO] Not a git repository; launching local Desktop app directly...
  goto :launch
)

echo [1/3] Checking for updates from GitHub (Hossam-app-web)...
git fetch origin main
if errorlevel 1 (
  echo [WARN] Could not reach GitHub (offline or auth issue). Launching current local version...
  goto :launch
)

git diff --quiet
if errorlevel 1 goto :dirty
git diff --cached --quiet
if errorlevel 1 goto :dirty

git pull --ff-only origin main
if errorlevel 1 (
  echo [WARN] Fast-forward pull was not possible. Please check git status manually.
  pause
  goto :launch
)
echo [OK] Repository is up to date.
goto :deps

:dirty
echo [WARN] You have local uncommitted changes. Skipping git pull to keep your work safe.
echo        Run "git status" if you want to review or commit them.

:deps
if exist ".venv\Scripts\python.exe" (
  fc /b "requirements.txt" ".venv\requirements.installed.txt" >nul 2>&1
  if errorlevel 1 (
    echo [2/3] Updating Python packages from requirements.txt...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if not errorlevel 1 (
      copy /y "requirements.txt" ".venv\requirements.installed.txt" >nul 2>&1
    )
  )
)

:launch
echo [3/3] Launching Desktop Application...
call "%~dp0run.bat"
exit /b %errorlevel%
