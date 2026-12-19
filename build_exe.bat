@echo off
setlocal
cd /d "%~dp0"

echo [1/3] Installing build dependencies...
py -3 -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
  echo Failed to install dependencies.
  exit /b 1
)

echo [2/3] Building single-file EXE...
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name HyCraftLauncher ^
  --add-data "web;web" ^
  --collect-all webview ^
  --collect-all clr_loader ^
  --collect-all pythonnet ^
  --hidden-import clr ^
  --hidden-import hycraft.native_settings ^
  main.py
if errorlevel 1 (
  echo Build failed.
  exit /b 1
)

echo [3/3] Done: dist\HyCraftLauncher.exe
exit /b 0