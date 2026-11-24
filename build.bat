@echo off
REM Build the packaged desktop app into dist\VAVE\.
REM Run from the project root: build.bat
REM Note: use `python -m PyInstaller`, not the pyinstaller.exe shim - the shim
REM can exit 1 silently on some installs.
.\venv\Scripts\python.exe -m PyInstaller ^
  --name VAVE --windowed ^
  --add-data "venv\Lib\site-packages\customtkinter;customtkinter/" ^
  --add-data "assistant;assistant/" ^
  --add-data "gui;gui/" ^
  --add-data "assets;assets/" ^
  --add-data "data\walkthroughs.json;data/" ^
  --collect-all chromadb ^
  --collect-all openwakeword ^
  --hidden-import pystray._win32 ^
  --icon "assets\icon.ico" ^
  --noconfirm ^
  vave_gui.py
echo.
echo Done. Now compile the installer:
echo   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" build\installer.iss
