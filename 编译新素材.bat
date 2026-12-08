@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在将 assets\raw 中的素材自动抠像、对齐尺度、生成首尾无缝衔接并光流补帧至 48fps 透明 WebP...
echo （如需 60fps 可手动运行：.venv\Scripts\python.exe tools\process_assets.py --fps 60 --motion-interp）
echo.
".venv\Scripts\python.exe" "tools\process_assets.py" --fps 48 --motion-interp
echo.
pause
