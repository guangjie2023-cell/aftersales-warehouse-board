@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 用可见窗口启动（排查问题时用）。平时请用桌面图标。
where python >nul 2>nul
if errorlevel 1 (
  echo 未找到 Python。请先安装 Python 3.10 或以上版本，安装时勾选 "Add python.exe to PATH"。
  pause
  exit /b
)
python app.py
pause
