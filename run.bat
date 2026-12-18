@echo off
setlocal
cd /d "%~dp0"
title HyCraft Launcher

echo ============================================
echo   HyCraft Launcher  -  WebView2 套壳启动器
echo ============================================

set "PY="
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo [!] 没有找到 Python，请先安装 Python 3.10+ 并勾选 Add to PATH
    pause
    exit /b 1
)

%PY% -c "import webview, requests" >nul 2>nul
if errorlevel 1 (
    echo [*] 首次运行，正在安装依赖 pywebview / requests ...
    %PY% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [!] 依赖安装失败，请检查网络；也可以手动执行：
        echo     %PY% -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)

echo [*] 正在启动 HyCraft 启动器...
%PY% main.py %*
if errorlevel 1 (
    echo.
    echo [!] 启动器异常退出，错误码 %errorlevel%
    pause
)
endlocal