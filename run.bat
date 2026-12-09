@echo off
chcp 936 >nul
cd /d "%~dp0"
title 出口锂电包装 · 云端图片批量上传

echo ============================================================
echo   出口锂电包装 - 云端图片批量上传工具
echo ============================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [X] 没有找到 python，请先安装 Python 3.10 及以上版本。
    pause
    exit /b 1
)

python -c "import playwright, flask, PIL" >nul 2>&1
if errorlevel 1 (
    echo [*] 首次运行，正在安装依赖...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [X] 依赖安装失败，请检查网络或使用国内镜像：
        echo     python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
        pause
        exit /b 1
    )
)

echo [*] 检查调试浏览器...
python -c "import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(('127.0.0.1',9222))==0 else 1)"
if errorlevel 1 (
    echo [*] 调试浏览器未启动，正在打开...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_browser.ps1"
    timeout /t 4 >nul
)

echo [*] 启动本地界面...
echo.
python app.py
pause
