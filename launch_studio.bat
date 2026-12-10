@echo off
chcp 65001 >nul
cd /d "%~dp0"

set MODE=browser
if /i "%~1"=="desktop" set MODE=desktop

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" run_studio.py --mode %MODE%
) else (
    python run_studio.py --mode %MODE%
)
pause
