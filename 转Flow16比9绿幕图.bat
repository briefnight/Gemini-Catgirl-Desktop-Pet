@echo off
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" "tools\pad_for_flow.py"
echo.
pause
