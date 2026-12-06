@echo off
chcp 65001 >nul
setlocal
title Bs Hieu - Oncology Meeting Assistant

cd /d "%~dp0\.."

echo ================================================================
echo   ZOOM RADAR STUDIO - KHOI DONG TU DONG (WINDOWS)
echo ================================================================

:: 1. Check Python
where python >nul 2>&1
if %errorlevel% neq 0 (
  echo [LOI] Khong tim thay Python 3.10+.
  echo Hay cai Python tai https://www.python.org/downloads/ (nho tich "Add Python to PATH").
  pause
  exit /b 1
)

:: 2. Auto-create virtual environment & install dependencies on first run
if not exist ".venv\Scripts\python.exe" (
  echo [SETUP] Dang tao moi truong ao (.venv) lan dau...
  python -m venv .venv
  if %errorlevel% neq 0 (
    echo [LOI] Khong tao duoc .venv.
    pause
    exit /b 1
  )
  echo [SETUP] Dang cai dat thu vien tu requirements.txt...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

:: 3. Determine port from .env (default 8765)
set PORT=8765
if exist ".env" (
  for /f "usebackq tokens=1,2 delims==" %%A in (".env") do (
    if /i "%%A"=="ZOOM_RADAR_PORT" set PORT=%%B
  )
)

:: 4. Start backend server if port not already listening
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue; if (-not $c) { Start-Process -FilePath '.venv\Scripts\python.exe' -ArgumentList 'server.py' -WorkingDirectory '%CD%' -WindowStyle Minimized; Start-Sleep -Seconds 2 }"

:: 5. Open standalone app window (Edge or Chrome, fallback default browser)
set URL=http://127.0.0.1:%PORT%
echo [OK] Dang mo tro ly hop ung buou Bs Hieu tai %URL% ...

where msedge >nul 2>&1
if %errorlevel%==0 (
  start "" msedge --app=%URL% --window-size=1320,820
  exit /b 0
)

where chrome >nul 2>&1
if %errorlevel%==0 (
  start "" chrome --app=%URL% --window-size=1320,820
  exit /b 0
)

start "" %URL%
endlocal
