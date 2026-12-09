@echo off
chcp 936 >nul
cd /d "%~dp0"
title 打包 - ELBP图片上传助手

echo ============================================================
echo   打包 ELBP图片上传助手.exe （单文件）
echo ============================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [X] 没有找到 python，请先安装 Python 3.10 及以上版本。
    pause
    exit /b 1
)

python -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo [*] 安装 PyInstaller ...
    python -m pip install pyinstaller
    if errorlevel 1 goto fail
)

echo [*] 生成图标 ...
python tools\make_icon.py

echo [*] 清理旧产物 ...
if exist dist rmdir /s /q dist
if exist build rmdir /s /q build

echo [*] 开始打包（约 1~3 分钟，exe 体积约 100~150MB）...
python -m PyInstaller --noconfirm --clean elbp_uploader.spec
if errorlevel 1 goto fail

echo.
echo [*] 自检 exe（会启动一次无头浏览器）...
"dist\ELBP图片上传助手.exe" --selftest
if errorlevel 1 goto failself

echo [*] 清理自检产生的文件 ...
if exist "dist\config.json" del /q "dist\config.json"
if exist "dist\logs" rmdir /s /q "dist\logs"
if exist "dist\downloads" rmdir /s /q "dist\downloads"
if exist "dist\chrome-profile" rmdir /s /q "dist\chrome-profile"
if exist "README.md" copy /y "README.md" "dist\README.md" >nul

echo.
echo ============================================================
echo   [OK] 打包完成
echo   文件： %cd%\dist\ELBP图片上传助手.exe
echo   分发时拷贝这一个 exe 即可（建议连 README.md 一起）。
echo ============================================================
pause
exit /b 0

:failself
echo.
echo [X] exe 自检未通过，请查看上面的输出。
pause
exit /b 1

:fail
echo.
echo [X] 打包失败，请查看上面的错误信息。
pause
exit /b 1
