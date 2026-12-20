@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python。请先安装 Python 3.12+ 并加入 PATH。
    pause
    exit /b 1
)
python -c "import PySide6, apscheduler" >nul 2>&1
if errorlevel 1 (
    echo 首次运行，正在安装依赖...
    python -m pip install PySide6 APScheduler
)
start "" pythonw main.py %*
exit /b 0
