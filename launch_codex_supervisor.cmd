@echo off
setlocal
cd /d %~dp0

if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" codex_supervisor_app.py
  exit /b %errorlevel%
)

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 codex_supervisor_app.py
  exit /b %errorlevel%
)

python codex_supervisor_app.py
