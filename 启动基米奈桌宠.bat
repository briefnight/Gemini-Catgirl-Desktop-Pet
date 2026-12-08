@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "run_pet.py"
) else (
    start "" ".venv\Scripts\python.exe" "run_pet.py"
)
