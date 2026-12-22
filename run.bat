@echo off
cd /d "%~dp0"
set "PYCMD="

py --version >nul 2>&1
if not errorlevel 1 set "PYCMD=py"

if not defined PYCMD (
  python --version >nul 2>&1
  if not errorlevel 1 set "PYCMD=python"
)

if not defined PYCMD (
  for /d %%D in ("%LOCALAPPDATA%\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.*") do (
    if exist "%%D\python.exe" set "PYCMD=%%D\python.exe"
  )
)

if not defined PYCMD (
  echo Python was not found. Please install Python 3.11 or newer from python.org
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Preparing the program for the first time, please wait...
  "%PYCMD%" -m venv .venv
  if errorlevel 1 (
    echo Failed to prepare the program.
    pause
    exit /b 1
  )
)

if not exist ".venv\ready.txt" (
  echo Installing required packages. Internet is needed only this one time...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Failed to install packages. Check the internet connection and run again.
    pause
    exit /b 1
  )
  echo ok> ".venv\ready.txt"
)

start "" ".venv\Scripts\pythonw.exe" main.py
exit /b 0
